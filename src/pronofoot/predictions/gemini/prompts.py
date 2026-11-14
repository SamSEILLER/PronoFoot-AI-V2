"""Prompt de recherche et de vérification du contexte extra-sportif."""
from __future__ import annotations

import json


def build_prompt(match: dict, phase: str, today: str) -> str:
    context = {
        "date_du_jour": today,
        "phase": phase,
        "match": {
            "id": match["match_id"],
            "competition": match.get("competition"),
            "home_team": match["home_team"],
            "away_team": match["away_team"],
            "kickoff_utc": match["kickoff_utc"],
        },
    }
    return f"""
Tu es un analyste documentaire spécialisé dans le football. Tu disposes de Google Search
pour rechercher des informations récentes sur le match. Réponds exclusivement en français.

CONTEXTE DU MATCH :
{json.dumps(context, ensure_ascii=False)}

MISSION :
Effectue une recherche web réelle et ciblée pour CE match, en couvrant les deux équipes.
Ne te limite pas aux informations déjà présentes dans le contexte.

Recherches à effectuer :
1. MÉTÉO : prévisions pour la ville du match à la date et à l'heure du coup d'envoi
   (température, pluie, vent, neige ou conditions inhabituelles). À J-7, indique clairement
   qu'il s'agit d'une prévision susceptible d'évoluer.
2. ABSENCES : blessures, indisponibilités, retours à l'entraînement et déclarations récentes
   des entraîneurs concernant les joueurs de Strasbourg et de Brest.
3. SUSPENSIONS : sanctions officielles, suspensions confirmées ou risque de suspension
   uniquement si une source fiable le documente.
4. ENJEU SPORTIF : classement actuel, dynamique de classement et enjeu concret du match
   (maintien, qualification européenne, titre), en vérifiant la saison et la compétition.
5. AUTRES ÉLÉMENTS : changement d'entraîneur, huis clos, déplacement, calendrier chargé
   ou autre événement susceptible d'influencer la préparation.

SOURCES ET FIABILITÉ :
- Priorité aux sites officiels des clubs, de la LFP, de la FFF, de l'UEFA et aux organismes
  météorologiques reconnus.
- Pour les blessures et compositions, privilégie les déclarations récentes du club ou
  de l'entraîneur. Les médias reconnus peuvent compléter, mais une rumeur reste incertaine.
- Recherche les informations concernant Strasbourg ET Brest.
- Distingue strictement confirmed, probable, uncertain et not_available.
- Une information confirmée doit être étayée par une source explicite. Ne transforme pas
  une absence de nouvelles en confirmation de disponibilité.
- Ne présente jamais une ancienne blessure comme actuelle sans vérification de son statut.
- N'invente aucun fait, nom de joueur, classement, date, source ou URL.
- Si une catégorie ne donne aucun résultat fiable, retourne not_available et explique
  brièvement la limite rencontrée.
- N'utilise pas tes connaissances mémorisées pour remplacer une recherche actuelle.
- Pas de pronostic, score prévu, pari, probabilité sportive ni conseil de mise.
- Ne répète pas les statistiques déjà fournies par les données du projet sauf si elles
  servent directement à expliquer l'enjeu.

FORMAT :
Retourne uniquement un JSON valide, sans Markdown ni texte avant/après :
{{
  "facts": [
    {{
      "category": "weather|absence|stakes|other",
      "team": "Strasbourg|Brest|both|null",
      "value": "fait concis en français, avec son contexte temporel",
      "status": "confirmed|probable|uncertain|not_available",
      "source_title": "titre exact de la source ou null",
      "source_url": "URL HTTPS exacte de la source ou null",
      "published_at": "date ISO si disponible, sinon null",
      "note": "limite, incertitude ou précision utile, sinon null"
    }}
  ]
}}

Pour chaque fait actuel, indique l'URL exacte d'une source consultée via Google Search.
N'invente jamais une URL. Si aucune source consultée ne soutient le fait, ne le présente
pas comme un fait : utilise not_available.
Date de collecte : {today}. Phase de collecte : {phase}.
""".strip()
