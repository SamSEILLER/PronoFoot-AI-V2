"""Independent V2 Poisson predictions for Over 1.5, Over 2.5 and BTTS."""
from __future__ import annotations
import json, math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
THRESHOLD_PERCENT = 70
MARKET_THRESHOLDS = {"over_1_5": 65, "over_2_5": 70, "btts": 70}
MODEL_NAME = "independent_poisson_total_goals_btts_v1"
MARKETS = ("over_1_5", "over_2_5", "btts")
def _valid_lambda(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
def over_probability(lambda_total: float, threshold_goals: int) -> float:
    """Probability of scoring strictly more than threshold_goals under Poisson."""
    if not _valid_lambda(lambda_total): raise ValueError("lambda_total doit être un nombre fini positif ou nul.")
    if threshold_goals not in (1, 2): raise ValueError("Seuls les seuils 1 et 2 sont pris en charge.")
    cumulative = sum((lambda_total ** k) / math.factorial(k) for k in range(threshold_goals + 1))
    return max(0.0, min(1.0, 1.0 - math.exp(-lambda_total) * cumulative))
def btts_probability(lambda_home: float, lambda_away: float) -> float:
    """BTTS probability from independent home/away Poisson lambdas."""
    if not _valid_lambda(lambda_home) or not _valid_lambda(lambda_away):
        raise ValueError("Les lambdas domicile/extérieur doivent être finis et positifs ou nuls.")
    return (1.0 - math.exp(-float(lambda_home))) * (1.0 - math.exp(-float(lambda_away)))

def _market(probability_yes: float, threshold: float = THRESHOLD_PERCENT) -> dict[str, Any]:
    yes = round(probability_yes * 100, 2); no = round(100 - yes, 2)
    prediction = "OUI" if probability_yes * 100 >= threshold else "NON"
    return {"probability_yes": yes, "probability_no": no, "prediction": prediction, "prediction_probability": yes if prediction == "OUI" else no, "threshold": threshold}
def predict_markets(lambda_home: Any, lambda_away: Any) -> dict[str, Any]:
    if not _valid_lambda(lambda_home) or not _valid_lambda(lambda_away): return {"status": "unavailable", "reason": "invalid_or_missing_lambda"}
    total = float(lambda_home) + float(lambda_away)
    return {"status": "available", "model": MODEL_NAME, "lambda_home": round(float(lambda_home), 4), "lambda_away": round(float(lambda_away), 4), "lambda_total": round(total, 4), "threshold": THRESHOLD_PERCENT, "markets": {"over_1_5": _market(over_probability(total, 1), MARKET_THRESHOLDS["over_1_5"]), "over_2_5": _market(over_probability(total, 2), MARKET_THRESHOLDS["over_2_5"]), "btts": _market(btts_probability(float(lambda_home), float(lambda_away)), MARKET_THRESHOLDS["btts"])}, "thresholds": MARKET_THRESHOLDS, "calibration_status": "not_calibrated"}
def build_predictions(goal_predictions: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    source_matches = goal_predictions.get("matches") if isinstance(goal_predictions, dict) else None
    if not isinstance(source_matches, dict): source_matches = {}
    output_matches: dict[str, Any] = {}
    for match_id, source in source_matches.items():
        if not isinstance(source, dict): continue
        expected = source.get("expected_goals"); expected = expected if isinstance(expected, dict) else {}
        prediction = {"status": "unavailable", "reason": "expected_goals_unavailable"} if expected.get("status") != "estimated" else predict_markets(expected.get("lambda_home"), expected.get("lambda_away"))
        output_matches[str(match_id)] = {"match_id": str(match_id), "competition_slug": source.get("competition_slug"), "season": source.get("season"), "kickoff_utc": source.get("kickoff_utc"), "home_team": source.get("home_team"), "away_team": source.get("away_team"), **prediction}
    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {"schema_version": 1, "engine": "V2", "model": MODEL_NAME, "generated_at_utc": current.isoformat().replace("+00:00", "Z"), "threshold": THRESHOLD_PERCENT, "thresholds": MARKET_THRESHOLDS, "markets": list(MARKETS), "source": "goal-predictions.json", "calibration_status": "not_calibrated", "matches": output_matches}
def write_predictions(root: Path | str | None = None, now: datetime | None = None) -> dict[str, Any]:
    from pronofoot.status import ROOT
    base = Path(root) if root is not None else ROOT
    source_path = base / "data/processed/goal-predictions.json"; output_path = base / "data/processed/over-under-v2-predictions.json"
    source = json.loads(source_path.read_text(encoding="utf-8")); payload = build_predictions(source, now=now)
    output_path.parent.mkdir(parents=True, exist_ok=True); output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload
def main() -> None:
    payload = write_predictions(); available = sum(item.get("status") == "available" for item in payload["matches"].values())
    print(f"Pronostics V2 Over 1.5 / Over 2.5 / BTTS : {available}/{len(payload['matches'])} matchs calculés.")
if __name__ == "__main__": main()
