"""Règles de sélection communes aux marchés V2."""
from __future__ import annotations
from typing import Any

NO_THRESHOLD_PCT = 60.0
NO_RULE_TEXT = "NON si la probabilité de OUI est strictement inférieure à 40 % (probabilité de NON strictement supérieure à 60 %) ; OUI au seuil du marché ; sinon NEUTRE."


def apply_frequency_selection(result: dict[str, Any], frequencies: dict[str, Any] | None,
                              threshold_pct: float, market: str) -> dict[str, Any]:
    """Applique les seuils communs V2. Les fréquences historiques ne pilotent pas la sélection."""
    if not isinstance(result, dict) or result.get("status") != "available":
        return result
    if (isinstance(threshold_pct, bool) or not isinstance(threshold_pct, (int, float))
            or not 0 <= float(threshold_pct) <= 100):
        raise ValueError("Le seuil OUI doit être compris entre 0 et 100.")
    p = result.get("probability_yes")
    if not isinstance(p, (int, float)) or isinstance(p, bool):
        return result
    if p >= float(threshold_pct):
        selection = "OUI"
    elif p < 40.0:
        selection = "NON"
    else:
        selection = "NEUTRE"
    updated = dict(result)
    updated.update({
        "selection": selection,
        "no_threshold_pct": NO_THRESHOLD_PCT,
        "no_rule": NO_RULE_TEXT,
        "selection_rule": "oui_at_market_threshold_no_if_probability_yes_strictly_lt_40_else_neutral",
    })
    return updated
