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

Le projet est conçu pour être exécuté depuis un environnement distant (par exemple un workflow GitHub Actions ou un service d'exécution hébergé), avec les dépendances et secrets configurés dans cet environnement.

**Aucun workflow d'exécution distant n'est encore configuré dans ce dépôt.** Il n'existe donc pas encore de procédure de lancement opérationnelle. La mise en place de cet environnement fera l'objet d'une étape séparée, après validation du code et des tests.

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

Lire [l'explication de l'architecture et du code](docs/architecture-et-code.md) pour comprendre le rôle de chaque fichier, le cheminement des données et les limites actuelles.

## État et précautions

Le socle technique est présent, mais la connexion réelle, la couverture effective du catalogue, les tests et le déploiement distant restent à valider. Aucune collecte historique ne doit être lancée avant validation explicite de la couverture des 11 compétitions et des saisons disponibles.
