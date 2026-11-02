# PronoFoot-AI-V2

Socle de collecte et de normalisation des historiques de matchs de football via PitchAPI.

## Objectif et périmètre actuel

- 11 compétitions configurées dans `config/competitions.json`.
- Jusqu'aux trois dernières saisons réellement disponibles par compétition.
- Niveau 1 : historique des matchs uniquement.
- Conservation séparée des réponses PitchAPI brutes et des matchs normalisés.
- Aucun endpoint de statistiques détaillées, compositions ou événements n'est utilisé à ce stade.
- Aucune collecte ne se déclenche automatiquement : les workflows sont manuels.

## Stockage des données

Les données sont conservées directement dans le dépôt Git, sans archive ZIP :

- `data/raw/pitchapi/{slug}/{season}.json` : réponse brute complète, classée par compétition et saison.
- `data/processed/matches/{slug}.json` : matchs normalisés, un fichier par compétition.
- `data/processed/collection_report.json` : bilan de la dernière collecte.

Les réponses brutes et les données normalisées restent dans des dossiers distincts. Les matchs normalisés sont fusionnés par `provider_match_id` : un match déjà connu est actualisé, un nouveau match est ajouté. Les saisons historiques qui ne sont pas recollectées restent conservées.

## Fonctionnement général

1. La configuration définit les compétitions suivies et le nombre de saisons souhaité.
2. Le client communique avec PitchAPI en utilisant le secret `PITCHAPI_KEY`.
3. Le catalogue fournisseur est rapproché des compétitions configurées ; aucun ID fournisseur n'est deviné.
4. Les saisons disponibles les plus récentes sont sélectionnées.
5. Les réponses brutes sont écrites dans `data/raw/pitchapi/`.
6. Les matchs sont normalisés et fusionnés dans `data/processed/matches/`.
7. Le workflow versionne les fichiers modifiés directement sur `main`.

Le champ `provider_record` des matchs normalisés conserve l'objet source pour faciliter la traçabilité.

## Connexion PitchAPI

- Base URL : `https://api.pitchapi.dev`
- Catalogue : `GET /v1/leagues`
- Matchs d'une ligue/saison : `GET /v1/leagues/{id}/matches?season=...&status=played`
- Authentification : en-tête `X-API-KEY`
- Secret : `PITCHAPI_KEY`

La clé ne doit jamais être écrite dans le dépôt, dans les logs ou partagée dans une conversation. Elle est fournie à GitHub Actions comme secret.

Référence fournisseur : https://pitchapi.dev/

## Workflows GitHub Actions

- **Audit catalogue PitchAPI** : audit manuel du catalogue et des correspondances.
- **Initialiser le stockage historique PitchAPI** : import unique de la collecte déjà validée du 2 novembre 2026 vers les dossiers versionnés.
- **Collecte historique PitchAPI** : collecte manuelle, fusion avec les fichiers existants et commit des changements sur `main`.

Le bootstrap doit être exécuté une fois avant la prochaine collecte habituelle afin d'importer les 8 172 matchs déjà récupérés. Il vérifie le rapport, les 32 fichiers bruts, les 11 fichiers normalisés et le total de matchs avant tout commit.

Consulter [la documentation des workflows](docs/workflows.md).

## Structure du dépôt

- `config/competitions.json` : liste des compétitions et limite de saisons.
- `src/pronofoot/pitchapi.py` : client HTTP PitchAPI.
- `src/pronofoot/collector.py` : résolution du catalogue et persistance des données.
- `src/pronofoot/normalizer.py` : conversion des matchs vers un format commun.
- `data/raw/pitchapi/` : réponses brutes classées par compétition et saison.
- `data/processed/matches/` : matchs normalisés classés par compétition.
- `data/processed/collection_report.json` : rapport de collecte.
- `tests/` : tests automatisés.
- `docs/` : documentation technique.

## État des données

Une collecte historique complète a été réalisée le 2 novembre 2026 : 11 compétitions et 8 172 matchs normalisés. Un audit indépendant du fichier collecté a confirmé la cohérence interne et la correspondance entre les données brutes et normalisées. Cet audit ne prouve pas l'exhaustivité absolue du catalogue fournisseur.

Les fichiers issus de cette collecte doivent encore être importés dans `main` par le workflow de bootstrap. Ne pas considérer le stockage permanent comme initialisé avant la réussite de ce workflow.
