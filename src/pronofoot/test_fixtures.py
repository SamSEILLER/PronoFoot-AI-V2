"""Génère un jeu de matchs de démonstration pour rejouer les 7 derniers jours."""
from __future__ import annotations
import json
import tempfile
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from pronofoot.match_history import build_match_history, _load_matches

def _parse_date(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except (TypeError, ValueError):
        return None

def generate_test_data(matches_root: Path = Path("data/processed/matches"),
                       output_root: Path = Path("data/processed"),
                       now: datetime | None = None, window_days: int = 7) -> dict[str, Any]:
    if window_days < 1:
        raise ValueError("window_days doit être supérieur ou égal à 1.")
    actual_now = (now or datetime.now(UTC)).astimezone(UTC)
    virtual_now = actual_now - timedelta(days=window_days)
    history = _load_matches(matches_root)
    fixtures, pre_cutoff, seen = [], [], set()
    for source in history:
        kickoff = _parse_date(source.get("kickoff_utc") or source.get("date"))
        if kickoff is None:
            continue
        if kickoff <= virtual_now:
            pre_cutoff.append(source)
        elif kickoff <= actual_now:
            identity = str(source.get("provider_match_id") or source.get("match_id") or
                           "|".join((str(source.get("kickoff_utc") or source.get("date")),
                                     str(source.get("home_team")), str(source.get("away_team")))))
            if identity in seen:
                continue
            seen.add(identity)
            item = deepcopy(source)
            item["id"] = source.get("id") or source.get("provider_match_id") or identity
            item["match_category"], item["status"] = "future", "not_started"
            item["home_score"], item["away_score"] = None, None
            item.pop("score", None)
            item.pop("result", None)
            provider = source.get("provider_record") or {}
            item["provider_record"] = {key: deepcopy(provider[key]) for key in ("home_team", "away_team")
                                       if isinstance(provider, dict) and key in provider}
            fixtures.append(item)
    fixtures.sort(key=lambda item: str(item.get("kickoff_utc") or item.get("date") or ""))
    output_root.mkdir(parents=True, exist_ok=True)
    metadata = {"mode":"test_replay","generated_at_utc":actual_now.isoformat(),
                "simulated_now_utc":virtual_now.isoformat(),"window_days":window_days,
                "matches_count":len(fixtures),"scores_hidden":True,"odds_included":False}
    (output_root / "matches_test.json").write_text(
        json.dumps({"metadata":metadata,"matches":fixtures},ensure_ascii=False,separators=(",",":")),
        encoding="utf-8")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        history_root, future_root = root/"history", root/"future"
        history_root.mkdir(); future_root.mkdir()
        (history_root/"history.json").write_text(json.dumps(pre_cutoff,ensure_ascii=False),encoding="utf-8")
        (future_root/"fixtures.json").write_text(json.dumps(fixtures,ensure_ascii=False),encoding="utf-8")
        generated_root = root/"generated"
        build_match_history(matches_root=history_root,output_root=generated_root,future_root=future_root)
        for source_name, target_name in (("recent-form.json","recent-form_test.json"),
                                         ("head-to-head.json","head-to-head_test.json")):
            (output_root/target_name).write_text((generated_root/source_name).read_text(encoding="utf-8"),encoding="utf-8")
    return metadata

def main() -> None:
    print(json.dumps(generate_test_data(),ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()
