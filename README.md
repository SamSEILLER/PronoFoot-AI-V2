# PronoFoot-AI-V2

Socle de collecte et de normalisation des historiques de matchs via PitchAPI.

## Périmètre V1

- 11 compétitions configurées.
- Jusqu'aux trois dernières saisons réellement disponibles par compétition.
- Niveau 1 uniquement : historiques de matchs.
- Conservation du JSON de réponse PitchAPI complet et normalisation des matchs.
- Aucun appel aux endpoints de statistiques détaillées, compositions ou événements.

## Connexion PitchAPI

La documentation officielle indique :
- Base URL : `https://api.pitchapi.dev`
- Catalogue : `GET /v1/leagues`
- Matchs d'une ligue/saison : `GET /v1/leagues/{id}/matches?season=...&status=played`
- Authentification : en-tête `X-API-KEY`
- Réponses enveloppées dans `data` (ou `error` en cas d'échec).

Référence : https://pitchapi.dev/

Le client utilise `PITCHAPI_KEY`. En local, copier `.env.example` vers `.env` et renseigner la clé. Dans GitHub Actions, le secret doit être référencé explicitement dans l'environnement du workflow sous le nom `PITCHAPI_KEY`. Le dépôt ne contient aucune clé. Ne jamais la committer ni la communiquer dans une conversation.

## Installation

Python 3.11 ou supérieur.

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell : .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

## Compétitions et saisons

Les 11 compétitions figurent dans `config/competitions.json`. Les slugs sont des identifiants locaux hérités de l'ancien projet ; ils ne sont pas les IDs PitchAPI. Le mapping est résolu par nom exact (ou alias explicitement déclaré) avec le catalogue retourné par `/v1/leagues`. Les entrées sans correspondance ou ambiguës restent sans ID : aucun identifiant n’est deviné. Les saisons PitchAPI sont des chaînes comme `2025/2026` ou des années calendaires. Le collecteur sélectionne les saisons récentes disponibles par compétition.

## Stockage

- `data/raw/pitchapi/{competition_slug}/{season}.json` : enveloppe de réponse complète, plus métadonnées de collecte.
- `data/processed/matches/{competition_slug}.json` : matchs normalisés, avec l'objet source complet dans `provider_record`.

Les données générées sont ignorées par Git. Les saisons avec slash sont enregistrées avec un tiret dans le nom de fichier.

## État et sécurité d'exécution

Le client sait interroger le catalogue et les matchs d'une saison, mais aucun script ne lance de collecte automatiquement. Aucun appel réseau n'a été lancé pendant cet audit. La première vérification réelle devra se limiter à une seule requête catalogue, puis à la validation du mapping des 11 compétitions. La collecte historique ne sera lancée qu'après validation explicite de la couverture.
