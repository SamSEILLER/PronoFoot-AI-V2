# PronoFoot-AI-V2

Socle de collecte et de normalisation des historiques de matchs de football via PitchAPI.

## Objectif et périmètre actuel

- 11 compétitions configurées dans `config/competitions.json`.
- Jusqu'aux trois dernières saisons réellement disponibles par compétition.
- Niveau 1 : historique des matchs uniquement.
- Conservation des réponses PitchAPI brutes et normalisation des matchs.
- Aucun endpoint de statistiques détaillées, compositions ou événements n'est utilisé à ce stade.
- Aucune collecte ne se déclenche automatiquement.

## Fonctionnement général

1. La configuration définit les compétitions suivies et le nombre de saisons souhaité.
2. Le client communique avec PitchAPI en utilisant la clé secrète configurée dans l'environnement d'exécution.
3. Le catalogue fournisseur est rapproché des compétitions configurées par nom exact ou alias explicite. Aucun ID fournisseur n'est deviné.
4. Les saisons disponibles sont triées et les plus récentes sont sélectionnées.
5. Les réponses complètes sont destinées à être archivées dans `data/raw/pitchapi/`.
6. Les matchs sont transformés en structure commune et destinés à être stockés dans `data/processed/matches/`. Le champ `provider_record` conserve l'objet source.

## Connexion PitchAPI

Paramètres prévus par le client :

- Base URL : `https://api.pitchapi.dev`
- Catalogue : `GET /v1/leagues`
- Matchs d'une ligue/saison : `GET /v1/leagues/{id}/matches?season=...&status=played`
- En-tête d'authentification par défaut : `X-API-KEY`
- Variable secrète : `PITCHAPI_KEY`

La référence fournisseur est disponible sur https://pitchapi.dev/.

La clé ne doit jamais être écrite dans le dépôt, dans un fichier suivi par Git, ni partagée dans une conversation. Elle doit être fournie au futur environnement d'exécution comme secret. Aucun environnement local n'est requis ni documenté pour ce projet.

## Exécution et déploiement

Une collecte historique manuelle est disponible via GitHub Actions. Elle récupère jusqu'aux trois dernières saisons disponibles des compétitions configurées. Elle ne s'exécute pas automatiquement.

Consulter [la documentation des workflows](docs/workflows.md) pour les étapes de lancement, les secrets requis, les artifacts, la vérification d'une exécution et le diagnostic.

## Structure du dépôt

- `config/competitions.json` : liste des compétitions et limite de saisons.
- `src/pronofoot/pitchapi.py` : client HTTP PitchAPI.
- `src/pronofoot/collector.py` : rapprochement du catalogue, sélection des saisons et fonctions de persistance.
- `src/pronofoot/normalizer.py` : conversion des objets match vers un format commun.
- `src/pronofoot/errors.py` : exception dédiée aux erreurs PitchAPI.
- `data/raw/pitchapi/` : emplacement prévu pour les réponses brutes.
- `data/processed/` : emplacement prévu pour les données normalisées.
- `tests/` : tests automatisés.
- `docs/` : documentation technique et explications du code.

## Documentation

- [Workflows GitHub Actions](docs/workflows.md)
- [Architecture et explication du code](docs/architecture-et-code.md)

## État et précautions

Le socle technique et le workflow de collecte historique sont présents. La connexion réelle à PitchAPI, la couverture effective du catalogue, les tests et le résultat de la première collecte restent à valider. Ne pas considérer la collecte comme réussie avant vérification du run et de son rapport.
