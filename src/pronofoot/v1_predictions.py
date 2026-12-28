"""Build the single public V1 feed while preserving legacy compatibility files.

The three specialized market payloads remain byte-for-byte data sources inside
this envelope. The V1-only match index is extracted from the existing combined
V1/V2 index so historical snapshots and final scores are retained.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.status import ROOT

OUTPUT = Path("data/processed/v1-predictions.json")
MARKET_FILES = {
    "over_1_5": "o15-v1-predictions.json",
    "over_2_5": "o25-v1-predictions.json",
    "btts": "btts-v1-predictions.json",
}


def _read_required(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"Fichier V1 absent ou JSON invalide : {path}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"Enveloppe JSON V1 invalide : {path}")
    return payload


def build_v1_predictions(root: Path | str | None = None,
                         now: datetime | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else ROOT
    current = (now or datetime.now(UTC)).astimezone(UTC)
    market_payloads = {
        market: _read_required(base / "data/processed" / filename)
        for market, filename in MARKET_FILES.items()
    }

    match_sets: dict[str, set[str]] = {}
    for market, payload in market_payloads.items():
        matches = payload.get("matches")
        if not isinstance(matches, dict):
            raise ValueError(f"Marché V1 {market}: champ matches invalide.")
        match_sets[market] = {str(match_id) for match_id in matches}
    reference_ids = match_sets["over_1_5"]
    for market, ids in match_sets.items():
        if ids != reference_ids:
            raise ValueError(f"Couverture V1 différente pour {market}.")

    combined = _read_required(base / "data/processed/prediction-engine-results.json")
    combined_matches = combined.get("matches")
    if not isinstance(combined_matches, list):
        raise ValueError("Index V1/V2 : champ matches invalide.")

    v1_matches: list[dict[str, Any]] = []
    for row in combined_matches:
        if not isinstance(row, dict):
            continue
        engines = row.get("engines")
        if not isinstance(engines, dict):
            continue
        v1_engine = engines.get("v1")
        if not isinstance(v1_engine, dict):
            continue
        # Keep only V1 engine data; V2 remains in the legacy combined feed.
        v1_matches.append({
            "match_id": row.get("match_id"),
            "competition": row.get("competition"),
            "season": row.get("season"),
            "kickoff_utc": row.get("kickoff_utc"),
            "home_team": row.get("home_team"),
            "away_team": row.get("away_team"),
            "historical": row.get("historical"),
            "current_season": row.get("current_season"),
            "actual": row.get("actual"),
            "engines": {"v1": v1_engine},
        })

    result = {
        "schema_version": 1,
        "engine": "v1",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "description": (
            "Source unique V1 : sorties spécialisées O1.5, O2.5 et BTTS, "
            "ainsi que les snapshots historiques et les scores réels V1. "
            "Les payloads de marché sont conservés sans recalcul."
        ),
        "markets": market_payloads,
        "matches": v1_matches,
        "counts": {
            "market_matches": len(reference_ids),
            "indexed_v1_matches": len(v1_matches),
            "historical_matches": sum(1 for row in v1_matches if row.get("historical")),
            "future_matches": sum(1 for row in v1_matches if row.get("historical") is False),
        },
    }
    output = base / OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    return result


def main() -> None:
    result = build_v1_predictions()
    print(
        "Source V1 unifiée : {} matchs de marchés, {} entrées V1 historiques/futures.".format(
            result["counts"]["market_matches"], result["counts"]["indexed_v1_matches"]
        )
    )


if __name__ == "__main__":
    main()
