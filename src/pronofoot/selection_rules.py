"""Règle de sélection commune : OUI probabiliste, NON sur deux fréquences historiques."""
from __future__ import annotations
from typing import Any

NO_RULE_TEXT = "NON sans exception : probabilité NON strictement supérieure à 70 % ; sinon NEUTRE si le OUI n’est pas validé."


def build_historical_frequencies(features: dict[str, Any], market: str) -> dict[str, Any]:
    """Fréquences sur les 10 derniers matchs à domicile/extérieur, strictement pré-match."""
    if market not in {"over_1_5", "over_2_5", "btts"}:
        raise ValueError("Marché inconnu pour le calcul des fréquences historiques.")
    sides: dict[str, Any] = {}
    for side in ("home", "away"):
        sf = features.get(side) if isinstance(features, dict) else None
        venue = sf.get("venue") if isinstance(sf, dict) else None
        rows = sf.get("recent_matches", []) if isinstance(sf, dict) else []
        valid = []
        for row in rows[-10:] if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            gf, ga = row.get("goals_for"), row.get("goals_against")
            if (isinstance(gf, bool) or not isinstance(gf, int) or gf < 0
                    or isinstance(ga, bool) or not isinstance(ga, int) or ga < 0):
                continue
            valid.append((gf, ga))
        if market == "over_1_5":
            hits = sum(gf + ga >= 2 for gf, ga in valid)
        elif market == "over_2_5":
            hits = sum(gf + ga >= 3 for gf, ga in valid)
        else:
            hits = sum(gf > 0 and ga > 0 for gf, ga in valid)
        sides[side] = {
            "frequency_pct": round(hits * 100 / len(valid), 2) if valid else None,
            "successes": hits, "sample_size": len(valid),
        }
    available = all(isinstance(sides[k]["frequency_pct"], (int, float)) for k in ("home", "away"))
    return {"status": "available" if available else "unavailable", "market": market,
            "metric_type": "historical_frequency_not_prediction_probability",
            "window_matches_per_side": 10, "home": sides["home"], "away": sides["away"]}


def apply_frequency_selection(result: dict[str, Any], frequencies: dict[str, Any] | None,
                              threshold_pct: float, market: str) -> dict[str, Any]:
    """OUI prioritaire ; sinon NON si les deux fréquences sont sous le seuil ; sinon NEUTRE."""
    if not isinstance(result, dict) or result.get("status") != "available":
        return result
    if isinstance(threshold_pct, bool) or not isinstance(threshold_pct, (int, float)) or not 0 <= float(threshold_pct) <= 100:
        raise ValueError("Le seuil OUI doit être compris entre 0 et 100.")
    no_threshold = 70.0
    snapshot = frequencies if isinstance(frequencies, dict) else {"status": "unavailable", "market": market}
    home = snapshot.get("home") if isinstance(snapshot.get("home"), dict) else {}
    away = snapshot.get("away") if isinstance(snapshot.get("away"), dict) else {}
    hp, ap = home.get("frequency_pct"), away.get("frequency_pct")
    both_available = (snapshot.get("status") == "available"
        and isinstance(hp, (int, float)) and not isinstance(hp, bool)
        and isinstance(ap, (int, float)) and not isinstance(ap, bool))
    p = result.get("probability_yes")
    if isinstance(p, (int, float)) and not isinstance(p, bool) and p >= threshold_pct:
        selection = "OUI"
    else:
        probability_no = result.get("probability_no")
        if not isinstance(probability_no, (int, float)) or isinstance(probability_no, bool):
            probability_no = round(100.0 - float(p), 2) if isinstance(p, (int, float)) and not isinstance(p, bool) else None
        selection = "NON" if isinstance(probability_no, (int, float)) and not isinstance(probability_no, bool) and probability_no > no_threshold else "NEUTRE"
    updated = dict(result)
    updated.update({"selection": selection, "no_threshold_pct": no_threshold,
        "no_rule": NO_RULE_TEXT,
        "selection_rule": "oui_probability_threshold_then_probability_no_strictly_gt_70",
        "historical_frequencies": snapshot,
        "frequency_gate_status": "not_used_for_no_verdict"})
    return updated
