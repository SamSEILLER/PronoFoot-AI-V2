"""Moteur V1 1X2 — tendance historique pondérée des confrontations directes."""
# Recalculation trigger after workflow validation fix.
from __future__ import annotations

import json
import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.status import ROOT

INPUT_H2H = Path("data/processed/head-to-head.json")
INPUT_FIXTURES = Path("data/processed/matches_future")
OUTPUT = Path("data/processed/1x2-v1-predictions.json")
MAX_MATCHES = 5
MIN_MATCHES = 2
MIN_TREND_PCT = 45.0
WEIGHTS = (5, 4, 3, 2, 1)
OUTCOME_ORDER = ("1", "2", "N")  # Priorité en cas d'égalité : équipe à domicile, extérieur, nul.


def normalize_team_name(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def pair_key(home: Any, away: Any) -> str:
    return "|".join(sorted((normalize_team_name(home), normalize_team_name(away))))


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return default


def valid_h2h(row: Any) -> bool:
    if not isinstance(row, dict):
        return False
    date = row.get("date")
    if not isinstance(date, str) or not date.strip():
        return False
    try:
        parsed = datetime.fromisoformat(date.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return False
    except ValueError:
        return False
    scores = (row.get("score_home"), row.get("score_away"))
    return all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in scores) and bool(row.get("home")) and bool(row.get("away"))


def dominant_outcomes(probabilities: dict[str, float]) -> list[str]:
    """Retourne tous les résultats à égalité en tête, sans appliquer le départage."""
    maximum = max(probabilities.values())
    return [
        outcome for outcome in OUTCOME_ORDER
        if abs(probabilities[outcome] - maximum) <= 1e-9
    ]


def dominant_outcome(probabilities: dict[str, float]) -> str:
    """Applique le départage uniquement pour afficher une tendance principale."""
    return dominant_outcomes(probabilities)[0]


def calculate_probabilities(rows: list[dict[str, Any]], upcoming_home: str, upcoming_away: str) -> dict[str, Any]:
    selected = rows[:MAX_MATCHES]
    if len(selected) < MIN_MATCHES:
        return {
            "status": "insufficient_history",
            "sample_count": len(selected),
            "probabilities": {"1": None, "N": None, "2": None},
            "prediction": None,
            "concentration_pct": None,
            "stability": "not_evaluable",
            "selected_matches": [],
            "warning": "Historique insuffisant : 2 confrontations valides minimum.",
        }

    totals = {"1": 0, "N": 0, "2": 0}
    details = []
    total_weight = 0
    for index, row in enumerate(selected):
        weight = WEIGHTS[index]
        historical_home = normalize_team_name(row["home"])
        home_key = normalize_team_name(upcoming_home)
        away_key = normalize_team_name(upcoming_away)
        score_home, score_away = row["score_home"], row["score_away"]
        if score_home == score_away:
            outcome = "N"
        else:
            historical_winner = historical_home if score_home > score_away else normalize_team_name(row["away"])
            outcome = "1" if historical_winner == home_key else "2" if historical_winner == away_key else None
        if outcome is None:
            continue
        totals[outcome] += weight
        total_weight += weight
        details.append({
            "date": row["date"], "home": row["home"], "away": row["away"],
            "score_home": score_home, "score_away": score_away,
            "competition_id": row.get("competition_id"),
            "competition_name": row.get("competition_name"),
            "weight": weight, "outcome_for_fixture": outcome,
        })

    if len(details) < MIN_MATCHES or total_weight <= 0:
        return {
            "status": "insufficient_history",
            "sample_count": len(details),
            "probabilities": {"1": None, "N": None, "2": None},
            "prediction": None,
            "concentration_pct": None,
            "stability": "not_evaluable",
            "selected_matches": details,
            "warning": "Historique insuffisant après réorientation des équipes.",
        }

    probabilities = {key: round(value * 100 / total_weight, 6) for key, value in totals.items()}
    # Corriger uniquement l'écart d'arrondi pour garantir une somme de 100 %.
    probabilities["2"] = round(100.0 - probabilities["1"] - probabilities["N"], 6)
    prediction = dominant_outcome(probabilities)
    concentration = probabilities[prediction]

    stability = "not_evaluable"
    stability_reason = "fewer_than_three_matches"
    if len(details) >= 3:
        remaining = details[:-1]
        reduced_totals = {"1": 0, "N": 0, "2": 0}
        for item in remaining:
            reduced_totals[item["outcome_for_fixture"]] += item["weight"]
        reduced_total = sum(reduced_totals.values())
        reduced_probabilities = {key: value * 100 / reduced_total for key, value in reduced_totals.items()}
        full_leaders = dominant_outcomes(probabilities)
        reduced_leaders = dominant_outcomes(reduced_probabilities)
        # Une égalité en tête ne constitue pas une stabilité : le départage
        # sert à afficher une tendance, pas à masquer l'ambiguïté statistique.
        if len(full_leaders) > 1:
            stability = "unstable"
            stability_reason = "tie_in_full_sample"
        elif len(reduced_leaders) > 1:
            stability = "unstable"
            stability_reason = "tie_after_removing_oldest"
        elif full_leaders[0] == reduced_leaders[0]:
            stability = "stable"
            stability_reason = "same_unique_dominant_outcome"
        else:
            stability = "unstable"
            stability_reason = "dominant_outcome_changed"

    warnings = []
    if len(details) == 2:
        warnings.append("ÉCHANTILLON TRÈS FAIBLE")
    if concentration < MIN_TREND_PCT:
        warnings.append("Aucune tendance suffisamment marquée")
    if stability == "unstable":
        warnings.append("PRONOSTIC INSTABLE")
    if stability == "not_evaluable":
        warnings.append("Stabilité non évaluable avec cet échantillon")

    return {
        "status": "available",
        "sample_count": len(details),
        "sample_limit": MAX_MATCHES,
        "weights": list(WEIGHTS[:len(details)]),
        "probabilities": probabilities,
        "prediction": prediction if concentration >= MIN_TREND_PCT else None,
        "dominant_outcome": prediction,
        "concentration_pct": concentration,
        "stability": stability,
        "stability_reason": stability_reason,
        "selected_matches": details,
        "warning": " ; ".join(warnings) if warnings else None,
        "metric_type": "weighted_h2h_historical_tendency_not_calibrated_match_probability",
    }


def build_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root)
    current = (now or datetime.now(UTC)).astimezone(UTC)
    h2h_payload = read_json(base / INPUT_H2H, {})
    pairs = h2h_payload.get("pairs", {}) if isinstance(h2h_payload, dict) else {}
    if not isinstance(pairs, dict):
        pairs = {}

    fixtures = []
    quality = {"fixtures_read": 0, "evaluated": 0, "insufficient_history": 0, "pair_missing": 0, "invalid_fixtures": 0}
    fixtures_root = base / INPUT_FIXTURES
    if fixtures_root.exists():
        for path in sorted(fixtures_root.glob("*.json")):
            rows = read_json(path, [])
            if not isinstance(rows, list):
                continue
            for fixture in rows:
                quality["fixtures_read"] += 1
                if not isinstance(fixture, dict):
                    quality["invalid_fixtures"] += 1
                    continue
                match_id = str(fixture.get("match_id") or fixture.get("provider_match_id") or "").strip()
                home, away = fixture.get("home_team"), fixture.get("away_team")
                kickoff = fixture.get("kickoff_utc")
                if not match_id or not home or not away or not isinstance(kickoff, str):
                    quality["invalid_fixtures"] += 1
                    continue
                try:
                    kickoff_dt = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
                    if kickoff_dt.tzinfo is None or kickoff_dt.astimezone(UTC) <= current:
                        continue
                except ValueError:
                    quality["invalid_fixtures"] += 1
                    continue
                pair = pairs.get(pair_key(home, away), {})
                history = pair.get("matches", []) if isinstance(pair, dict) else []
                valid_rows = [row for row in history if valid_h2h(row)]
                valid_rows.sort(key=lambda row: row["date"], reverse=True)
                result = calculate_probabilities(valid_rows, str(home), str(away))
                result.update({
                    "match_id": match_id,
                    "competition_slug": fixture.get("competition_slug"),
                    "season": fixture.get("season"),
                    "kickoff_utc": kickoff,
                    "home_team": home,
                    "away_team": away,
                    "source_pair_key": pair_key(home, away),
                    "source": "data/processed/head-to-head.json",
                })
                if not history:
                    quality["pair_missing"] += 1
                if result["status"] == "insufficient_history":
                    quality["insufficient_history"] += 1
                else:
                    quality["evaluated"] += 1
                fixtures.append((match_id, result))

    # Conserver les snapshots pré-match déjà publiés lorsque les rencontres
    # quittent le flux des fixtures futures. Les probabilités historiques ne
    # sont jamais recalculées après le coup d'envoi.
    previous_payload = read_json(base / OUTPUT, {})
    previous_matches = previous_payload.get("matches", {}) if isinstance(previous_payload, dict) else {}
    if isinstance(previous_matches, dict):
        current_ids = {match_id for match_id, _ in fixtures}
        for match_id, previous in previous_matches.items():
            if match_id not in current_ids and isinstance(previous, dict):
                archived = dict(previous)
                archived["historical"] = True
                fixtures.append((str(match_id), archived))

    final_scores = {}
    history_root = base / "data/processed/matches"
    if history_root.exists():
        for path in sorted(history_root.glob("*.json")):
            rows = read_json(path, [])
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                mid = str(row.get("match_id") or row.get("provider_match_id") or "").strip()
                status = str(row.get("status") or "").strip().casefold().replace("-", "_").replace(" ", "_")
                home_score, away_score = row.get("home_score"), row.get("away_score")
                if mid and status in {"finished", "ft", "full_time", "fulltime", "ended", "completed", "played", "after_extra_time", "after_penalties"} and all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in (home_score, away_score)):
                    final_scores[mid] = {"home_score": home_score, "away_score": away_score}
    merged = {}
    for match_id, item in fixtures:
        if item.get("historical") and match_id in final_scores:
            item["actual"] = final_scores[match_id]
        merged[match_id] = item

    return {
        "schema_version": 1,
        "engine": "1X2 V1",
        "model": "weighted_head_to_head_linear_5_4_3_2_1",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "source": "data/processed/head-to-head.json + data/processed/matches_future/*.json",
        "parameters": {
            "maximum_h2h_matches": MAX_MATCHES,
            "minimum_h2h_matches": MIN_MATCHES,
            "recency_weights": list(WEIGHTS),
            "minimum_prediction_threshold_pct": MIN_TREND_PCT,
            "tie_break_priority": ["1", "2", "N"],
            "stability_check": "recalculate_after_removing_oldest_selected_match",
        },
        "matches": merged,
        "quality": quality,
        "metric_type": "historical_tendency_not_calibrated_match_probability",
    }


def write_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    payload = build_predictions(root, now)
    output = Path(root) / OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = write_predictions()
    quality = payload["quality"]
    print(f"1X2 V1 : {quality['evaluated']} matchs calculés, {quality['insufficient_history']} historiques insuffisants.")


if __name__ == "__main__":
    main()
