"""Prompt de collecte du contexte extra-sportif, sans prédiction."""
from __future__ import annotations
import json

def build_prompt(match: dict, phase: str, today: str) -> str:
    context = {
        "date_du_jour": today, "phase": phase,
        "match": {
            "id": match["match_id"], "competition": match.get("competition"),
            "home_team": match["home_team"], "away_team": match["away_team"],
            "kickoff_utc": match["kickoff_utc"],
        },
    }
    return f"""
Tu es un assistant de documentation sportive. Tu ne disposes d’aucun outil de recherche
sur le web et ne peux pas vérifier les informations en temps réel. Réponds en français.

Contexte : {json.dumps(context, ensure_ascii=False)}

Uniquement des faits contextuels, jamais de pronostic, score prévu, pari ou probabilité.
Évalue les catégories météo, absences, enjeu sportif et autres faits uniquement à partir
des informations fournies dans le contexte. Pour toute information actuelle non présente
dans le contexte (météo, blessures, suspensions, compositions, classement récent),
retourne status=not_available. N'invente aucun fait, aucune source, aucune URL ni date.

Retourne uniquement un JSON :
{{"facts":[{{"category":"weather|absence|stakes|other",
"value":"description concise en français",
"status":"confirmed|probable|uncertain|not_available",
"source_title":"titre exact ou null","source_url":"URL exacte ou null",
"published_at":"date ISO ou null","note":"limite utile ou null"}}]}}

Sans accès au web, retourne not_available pour les catégories qui nécessitent une
vérification externe. N'utilise pas de connaissance mémorisée comme information actuelle.
Phase : {phase}. Date de collecte : {today}.
N'anticipe pas des informations qui ne sont pas encore publiées.
""".strip()
