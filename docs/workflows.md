# Workflows GitHub Actions

Ce document décrit les workflows réellement présents dans `.github/workflows/`.

## 1. Vue d'ensemble

| Workflow | Déclenchement | Rôle |
|---|---|---|
| Synchronisation des matchs PitchAPI | Cron quotidien (garde-fou 02:00 Europe/Paris) ou manuel | Collecte les matchs passés/futurs, calcule statistiques et prévisions de buts, versionne les données dans V2 |
| Collecte des cotes - matchs prochaines 48H | Après la fin de PitchAPI ou manuel | Collecte les marchés Unibet et versionne snapshots et rapports dans V2 |
| Collecte météo Open-Meteo - J-7 et J-2 | Après la fin d'Odds ou manuel | Collecte les prévisions météo et versionne les fichiers dans V2 |
| Publication des données du site public | Après ESPN / PitchAPI (`workflow_run`) ; manuel | Publie en une fois les JSON et le rapport ESPN dans `SamSEILLER/PronoFoot-AI-interface` |
| Audit catalogue PitchAPI | Manuel uniquement | Vérifie le catalogue et publie un artifact de diagnostic |
| Collecte des compositions PitchAPI | Après la fin de la météo ou manuel | Collecte les compositions J-7/J-2/J-1 ; PitchAPI est l'unique fournisseur de cette collecte |
| Rapprochement historique ESPN / PitchAPI | Après les compositions ou manuel | Compare les matchs terminés, scores, statistiques et compositions des deux fournisseurs ; publie le rapport dans V2 |

Les horaires cron GitHub Actions sont exprimés en UTC. 05:30 UTC correspond à 06:30 à Paris en hiver et 07:30 en été ; 06:00 UTC correspond à 07:00 à Paris en hiver et 08:00 en été.

V2 est la source de vérité. La chaîne quotidienne est séquentielle : PitchAPI → Odds / Unibet → Open-Meteo → compositions PitchAPI → rapprochement historique ESPN / PitchAPI → publication publique. Chaque étape démarre à la fin de la précédente ; les workflows aval continuent même si une étape intermédiaire se termine en échec, afin que les statuts et les données disponibles puissent être publiés. Les déclenchements manuels suivent le même enchaînement.

## 2. Collecte PitchAPI

Fichier : `.github/workflows/pitchapi-historical.yml`. Le workflow initialise ou répare uniquement les saisons historiques absentes/incomplètes, puis récupère les nouveaux résultats via l'endpoint documenté PitchAPI `/v1/date/{date}?status=played`. Les réponses quotidiennes sont filtrées par ID de compétition et fusionnées dans les historiques normalisés par identifiant de match. Les saisons déjà complètes ne sont donc plus retéléchargées à chaque exécution. Les fixtures `upcoming` sont actualisées séparément pour la saison courante. Le workflow calcule ensuite les statistiques descriptives de saison et les estimations pré-match de buts attendus. Les changements sont commités dans V2. Un artifact de diagnostic est conservé 30 jours.

Le cron est unique : `01:00 UTC` chaque jour, soit 02:00 à Paris en hiver et 03:00 en été. Le lancement manuel reste disponible. Cette exécution unique évite de déclencher deux fois la chaîne aval avec deux événements cron.

### Fonctionnement incrémental des résultats

- Premier lancement avec le nouveau mécanisme : balayage des 14 derniers jours via l'endpoint par date ; les historiques déjà présents sont conservés.
- Exécutions suivantes : reprise depuis le dernier jour réussi avec 7 jours de recouvrement, pour intégrer les scores publiés en retard et les changements de statut.
- Une saison n'est téléchargée intégralement que si son historique local est absent ou inférieur au dernier décompte connu dans `collection_report.json`.
- Les résultats sont fusionnés par `provider_match_id` : un match existant est actualisé, un nouveau match est ajouté, sans doublon.
- Le curseur n'avance qu'après le succès de toutes les requêtes de date et de la fusion. En cas d'erreur, la prochaine exécution reprend la plage non validée.
- Le rapport expose `incremental_played_sync`, `bootstrap_seasons` et `historical_api_requests` pour auditer les appels et les volumes.

La documentation PitchAPI confirme que `GET /v1/date/{date}` retourne les matchs couverts d'une journée et accepte `status=played` : [référence officielle](https://pitchapi.dev/).

Données principales :
- `data/raw/pitchapi/` : réponses brutes complètes des saisons téléchargées lors d'un bootstrap ou d'une réparation ;
- `data/raw/pitchapi_future/` : réponses brutes des fixtures ;
- `data/raw/pitchapi_dates/YYYY-MM-DD.json` : réponses brutes de la synchronisation incrémentale par date ;
- `data/processed/pitchapi-incremental-state.json` : curseur de la dernière date traitée avec succès ;
- `data/processed/matches/` et `data/processed/matches_future/` : matchs normalisés ;
- `data/processed/season-goals.json` : statistiques historiques descriptives ;
- `data/processed/goal-predictions.json` : estimations de buts attendus calculées sans fuite temporelle ;
- `data/processed/site-status.json` : statut consolidé des sources.

## 3. Collecte des cotes Unibet

Fichier : `.github/workflows/odds-unibet-collection.yml`. Le workflow démarre après la fin de `Synchronisation des matchs PitchAPI` et peut aussi être lancé manuellement. Il lit les matchs futurs présents dans V2, filtre les coups d'envoi dans les 48 prochaines heures, interroge Odds-API.io pour Unibet, rapproche les événements puis versionne les réponses brutes, snapshots et rapports.

Le budget interne est limité à 20 requêtes par exécution, découverte comprise. Les réponses sont conservées telles que fournies ; un marché absent ou une cote manquante n'est jamais reconstitué.

Emplacements :
- `data/raw/odds-api/YYYY-MM-DD/` ;
- `data/processed/odds/unibet/YYYY-MM-DD/`.

Le fichier public `odds_latest.json` est assemblé par le workflow central à partir du snapshot le plus récent.

## 4. Collecte météo Open-Meteo

Fichier : `.github/workflows/open-meteo-weather.yml`. Le workflow est déclenché après la fin du workflow Odds ou manuellement. Il poursuit la chaîne même si Odds se termine en échec ; les statuts de fraîcheur et d'erreur restent visibles. Le collecteur sélectionne les matchs dans sa fenêtre de prévision et utilise les coordonnées vérifiées du stade, puis celles de la ville si nécessaire. Sans coordonnées vérifiées, aucune requête n'est effectuée et le cas est signalé.

Les prévisions sont enregistrées dans `data/processed/weather/{provider_match_id}.json`. J-7 crée une première prévision et J-2 l'actualise. Une prévision reste une prévision, pas une observation météorologique.

Référence : [Collecte météo Open-Meteo](open-meteo-weather.md).

## 5. Publication centralisée des données publiques

Fichier : `.github/workflows/publish-site-status.yml`. Le nom historique du fichier est conservé, mais le workflow publie désormais l'ensemble des jeux de données utilisés par l'interface.

Déclenchement :
- après la fin des workflows PitchAPI, Odds, météo ou compositions (`workflow_run`) ;
- manuellement depuis Actions.

Les exécutions source terminées en succès ou en échec déclenchent la publication, afin de synchroniser également les statuts d'erreur générés par les étapes de fin de collecte.

Le workflow vérifie `PUBLIC_INTERFACE_TOKEN`, récupère les deux dépôts, régénère le statut, les classements, les historiques récents, les confrontations, les statistiques de saison et les prévisions de buts, agrège les matchs futurs et la météo, puis construit `odds_latest.json` depuis le snapshot Unibet le plus récent. Il publie les fichiers dans `data/` du dépôt de l'interface et commit uniquement en cas de différence.

Jeux publiés : `site-status.json`, `standings.json`, `matches_future.json`, `recent-form.json`, `head-to-head.json`, `weather.json`, `season-goals.json`, `goal-predictions.json`, `odds_latest.json`, `compositions.json`, `espn-pitchapi-historical.json`, et `match-analytics.json` si ce dernier fichier existe dans V2.

Le workflow central ne lance aucune collecte fournisseur et ne consomme aucun quota PitchAPI, Odds-API.io ou Open-Meteo.

Secret requis : créer dans V2 `PUBLIC_INTERFACE_TOKEN`, avec un fine-grained PAT limité au dépôt `SamSEILLER/PronoFoot-AI-interface` et la permission **Contents: Read and write**. Le compte propriétaire du token doit disposer d'un droit d'écriture sur le dépôt cible. Ne jamais versionner ni communiquer ce token.

## 6. Audit catalogue PitchAPI

Fichier : `.github/workflows/pitchapi-catalogue-audit.yml`. Lancement manuel depuis Actions. Il compare le catalogue fournisseur aux compétitions configurées et publie un artifact temporaire sans modifier les données de production.

## 7. Compositions et rapprochement ESPN

Le workflow `.github/workflows/pitchapi-compositions.yml` démarre après la fin de la collecte météo. Il collecte uniquement les compositions PitchAPI pour les matchs futurs. Il n'appelle plus API-Football et ne requiert donc plus de secret API-Football. Le fichier `data/processed/compositions.json` ne contient que les instantanés PitchAPI.

Le workflow `.github/workflows/espn-historical-reconciliation.yml` exécute le rapprochement historique **tous les jours à 05:30 UTC** et peut également être lancé manuellement. Il utilise ESPN en parallèle de PitchAPI pour auditer les matchs terminés, les scores, les statistiques et les listes de joueurs. À chaque exécution, il examine les cinq derniers matchs terminés par compétition. Il publie un rapport de diagnostic temporaire ; il ne remplace pas les instantanés PitchAPI ni ne les fusionne sans validation.

Le rapport est un artifact GitHub Actions conservé 30 jours. La fréquence quotidienne améliore la fraîcheur du contrôle, mais ne signifie pas que les statistiques ou les compositions sont déjà harmonisées et validées pour la prédiction.

## 8. Secrets et stockage

Secrets du dépôt V2 :
- `PITCHAPI_KEY` : collecte PitchAPI, compositions et audit catalogue ;
- `ODDS_API_KEY` : collecte Odds-API.io ;
- `PUBLIC_INTERFACE_TOKEN` : écriture dans le dépôt de l'interface.

Les JSON commités dans V2 constituent le stockage permanent. Les artifacts GitHub Actions sont des copies de diagnostic temporaires, conservées 30 jours.
