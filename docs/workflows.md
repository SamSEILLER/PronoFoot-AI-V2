# Workflows GitHub Actions

Ce document décrit les workflows réellement présents dans .github/workflows/ et la manière de les utiliser.

## 1. Vue d'ensemble

| Workflow GitHub Actions | Déclenchement | Effet |
|---|---|---|
| **Synchronisation des matchs PitchAPI** | Automatique chaque jour à 02:00 (Europe/Paris) et manuel | Récupère les matchs passés et futurs ; met à jour les JSON et les commit sur main |
| **Collecte des cotes - matchs prochaines 48H** | Planifiée ou manuelle | Réutilise les matchs futurs locaux, collecte les marchés Unibet des 48 prochaines heures et versionne les snapshots |
| **Collecte météo Open-Meteo - J-7 et J-2** | Après la fin réussie du workflow Odds, ou lancement manuel | Lit les coordonnées vérifiées du référentiel statique des stades et collecte la météo au coup d'envoi à J-7/J-2 |
| **Audit catalogue PitchAPI** | Manuel uniquement | Vérifie le catalogue et les correspondances des compétitions ; publie les rapports en artifact sans modifier main |
| **Publication du statut vers le site public** | Automatique après modification du statut sur main, ou manuel | Copie `site-status.json` vers le dépôt public `PronoFoot-AI-interface` et le publie sur main |

Le stockage historique est déjà initialisé dans main. Le workflow de bootstrap ponctuel n'est donc plus nécessaire.

## 2. Synchronisation des matchs PitchAPI

Fichier : .github/workflows/pitchapi-historical.yml

### Déclenchement manuel

1. Ouvrir l'onglet Actions du dépôt GitHub.
2. Sélectionner **Synchronisation des matchs PitchAPI**.
3. Cliquer sur Run workflow, choisir main, puis confirmer.

Le lancement manuel exécute immédiatement la synchronisation, sans contrôle de l'horaire.

### Déclenchement automatique

Le workflow vise **02:00, heure de Paris**, tous les jours. GitHub Actions utilise UTC ; deux déclencheurs couvrent les deux périodes de l'année :

- 00:00 UTC lorsque Paris est à l'heure d'été (UTC+2) ;
- 01:00 UTC lorsque Paris est à l'heure d'hiver (UTC+1).

Un contrôle dans le workflow vérifie le fuseau Europe/Paris et ne laisse passer que l'exécution correspondant à 02:00 locale. L'autre exécution planifiée s'arrête sans appeler PitchAPI. GitHub peut retarder les événements planifiés.

### Ce que fait la synchronisation

1. Récupère la branche main, avec les JSON déjà versionnés.
2. Lit config/competitions.json et vérifie les correspondances avec le catalogue PitchAPI.
3. Sélectionne jusqu'aux trois saisons les plus récentes disponibles.
4. Récupère les rencontres status=played, met à jour les réponses brutes et fusionne les matchs normalisés dans l'historique.
5. Si match_futur=true, récupère également status=upcoming et actualise les fichiers du calendrier futur.
6. Génère les statistiques de saison, puis les estimations de buts attendus (λ) dans `data/processed/goal-predictions.json` à partir des seuls matchs antérieurs de la même compétition et saison.
7. Écrit le rapport, puis commit et push les JSON modifiés sur main.
8. Publie un artifact de diagnostic conservé 30 jours.

La fusion se fait avec provider_match_id. Les saisons et matchs existants qui ne sont pas renvoyés lors d'une collecte ne sont pas supprimés.

### Classement et stockage des rencontres

- Matchs passés bruts : data/raw/pitchapi/{slug}/{season}.json.
- Matchs passés normalisés : data/processed/matches/{slug}.json.
- Matchs futurs bruts : data/raw/pitchapi_future/{slug}/{season}.json.
- Matchs futurs normalisés : data/processed/matches_future/{slug}.json.
- Estimations pré-match : `data/processed/goal-predictions.json`, également publié dans `data/goal-predictions.json` sur le dépôt public.

Le flux PitchAPI played est la référence pour le passage vers l'historique. La date initiale seule ne suffit pas à classer un match comme passé.

## 3. Collecte des cotes - matchs prochaines 48H

Fichier : .github/workflows/odds-unibet-collection.yml

### Déclenchement automatique

Le workflow est déclenché par la fin de **Synchronisation des matchs PitchAPI**, uniquement lorsque :
- la collecte PitchAPI a été déclenchée par le cron schedule ;
- elle s'est terminée avec le résultat success ;
- il s'agit de la première tentative.

Une collecte PitchAPI lancée manuellement déclenche également Odds si elle se termine avec le résultat `success` (première tentative uniquement). Une collecte PitchAPI échouée ou annulée ne déclenche pas Odds. Le workflow Unibet n'a pas de cron séparé.

### Déclenchement manuel

1. Ouvrir l'onglet Actions du dépôt V2.
2. Sélectionner **Collecte des cotes - matchs prochaines 48H**.
3. Cliquer sur Run workflow.
4. Choisir main, puis confirmer.
5. Consulter le statut et le rapport de collecte.

### Fonctionnement et limite de requêtes

Le collecteur src/pronofoot/odds_collector.py :
1. lit les fichiers data/processed/matches_future/ sans appeler PitchAPI ;
2. conserve les matchs dont le coup d'envoi se situe dans les 48 heures suivant l'exécution ;
3. effectue une découverte Odds-API.io par /v3/events, filtrée sur football, statut pending, bookmaker Unibet et fenêtre temporelle ;
4. rapproche les événements par compétition, équipes dans le même ordre et horaire à dix minutes maximum ;
5. refuse les correspondances absentes ou ambiguës ;
6. demande les prix avec /v3/odds/multi, par lots de dix événements, sans paramètre markets afin de récupérer tous les marchés et lignes retournés ;
7. écrit les réponses brutes, les snapshots normalisés et un rapport ;
8. commit les fichiers modifiés sur main et publie un artifact de diagnostic de 30 jours.

Le budget par exécution est fixé à **20 requêtes au total**, découverte comprise, via ODDS_MAX_REQUESTS_PER_RUN. Cela permet jusqu'à 19 appels groupés de prix, soit 190 événements au maximum si tous sont rapprochés. Ce plafond est un garde-fou interne et ne représente pas le quota contractuel de ton compte. En cas de HTTP 429, le collecteur arrête immédiatement les appels restants, sans retry agressif.

### Statuts du rapport

- COMPLETE : tous les matchs locaux de la fenêtre ont été rapprochés et les réponses Unibet sont présentes.
- PARTIAL : couverture incomplète, match non rapproché/ambigu, erreur, absence de marché ou budget atteint.
- PARTIAL_RATE_LIMITED : HTTP 429 ; les appels suivants ont été arrêtés.
- NO_FIXTURES : aucun fichier de matchs futurs n'a été trouvé dans le checkout ; le collecteur s'arrête avant tout appel Odds-API.io et retourne une erreur pour rendre le problème visible.

Un marché absent reste absent. Aucune cote n'est inventée et aucune observation historique n'est utilisée pour combler une absence.

### Emplacement des fichiers

- Réponses brutes : data/raw/odds-api/YYYY-MM-DD/.
- Snapshots : data/processed/odds/unibet/YYYY-MM-DD/snapshot-HHMMSSZ.json.
- Rapports : data/processed/odds/unibet/YYYY-MM-DD/collection-report-HHMMSSZ.json.

Les marchés sont conservés tels que renvoyés par le fournisseur, avec les noms, lignes, sélections, prix, horodatages et champs supplémentaires. Voir [Collecte des cotes Unibet](odds-unibet.md).

## 4. Audit catalogue PitchAPI

Fichier : .github/workflows/pitchapi-catalogue-audit.yml

Ce workflow est **manuel uniquement** et ne modifie pas les fichiers versionnés dans main.

1. Ouvrir l'onglet Actions.
2. Sélectionner **Audit catalogue PitchAPI**.
3. Cliquer sur Run workflow, choisir main, puis confirmer.
4. Télécharger l'artifact pitchapi-catalogue-audit.

L'artifact contient le catalogue PitchAPI brut et le rapport de comparaison.


## 5. Publication du statut vers le site public

Fichier : `.github/workflows/publish-site-status.yml`

Lien direct : [Publication du statut vers le site public](https://github.com/SamSEILLER/PronoFoot-AI-V2/actions/workflows/publish-site-status.yml)

Ce workflow publie le statut consolidé généré par PitchAPI ou Odds-API.io vers le dépôt public `SamSEILLER/PronoFoot-AI-interface`.

### Déclenchement

- Automatique lorsqu'un push sur `main` modifie `data/processed/site-status.json` ou le workflow de publication.
- Manuel depuis Actions → **Publication du statut vers le site public** → Run workflow.

### Fonctionnement

1. Vérifie la présence du secret `PUBLIC_INTERFACE_TOKEN`.
2. Récupère le dépôt moteur sur `main`.
3. Clone `SamSEILLER/PronoFoot-AI-interface` sur `main` dans `public-site`.
4. Copie `data/processed/site-status.json` vers `public-site/data/site-status.json`.
5. Commit et push le fichier uniquement si son contenu a changé.

Le site public lit ce fichier depuis son propre dépôt. La publication ne lance aucune collecte de données et ne consomme pas de quota PitchAPI/Odds.

### Secret et droits requis

Créer dans le dépôt privé V2 le secret Actions nommé exactement `PUBLIC_INTERFACE_TOKEN`. Il doit contenir un fine-grained personal access token limité au dépôt `SamSEILLER/PronoFoot-AI-interface`, avec la permission **Contents: Read and write** (Metadata: read-only est accordé automatiquement). Ne jamais communiquer ni versionner ce token. Le compte propriétaire du token doit également disposer d'un droit d'écriture (`Write` ou supérieur) sur le dépôt cible. Si le checkout du dépôt public réussit mais que `git push` renvoie HTTP 403 (« Permission denied »), vérifier que le token appartient au bon compte, que `PronoFoot-AI-interface` est sélectionné dans **Repository access**, que **Contents: Read and write** est bien accordé, puis régénérer le token si nécessaire et remplacer le secret `PUBLIC_INTERFACE_TOKEN` dans le dépôt V2. Vérifier aussi les éventuelles politiques d'organisation ou règles de protection de `main`.

Si le fichier source `data/processed/site-status.json` n'existe pas encore dans `main`, la publication ne peut pas réussir : exécuter d'abord la synchronisation PitchAPI pour le générer et le versionner.

## 6. Secrets et permissions

Configurer les secrets dans Settings → Secrets and variables → Actions du dépôt privé :

- PITCHAPI_KEY : synchronisation des matchs PitchAPI et audit catalogue ;
- ODDS_API_KEY : collecte des événements et marchés Odds-API.io / Unibet ;
- PUBLIC_INTERFACE_TOKEN : publication de `site-status.json` vers le dépôt public `SamSEILLER/PronoFoot-AI-interface` (Contents: Read and write sur ce dépôt uniquement).

Ne jamais écrire les valeurs des secrets dans un fichier du dépôt, les paramètres enregistrés ou les logs. Le workflow PitchAPI et le workflow Unibet utilisent contents: write pour versionner les données dans main.

## 7. Stockage permanent et artifacts

Les fichiers JSON dans data/ versionnés sur main constituent le stockage permanent. Les artifacts GitHub Actions sont uniquement des copies de diagnostic temporaires, conservées 30 jours.


## 8. Collecte météo Open-Meteo

Fichier : `.github/workflows/open-meteo-weather.yml`

Le workflow est déclenché après la fin réussie de **Collecte des cotes - matchs prochaines 48H** (`workflow_run`) ou manuellement. Il ne bloque donc pas la collecte des cotes.

### Fonctionnement

1. Lit les rencontres futures PitchAPI.
2. Sélectionne les matchs dans la fenêtre de prévision définie par le collecteur (J-7 à J-2).
3. Identifie l'équipe à domicile avec son identifiant PitchAPI dans `data/reference/stadiums.json`.
4. Utilise les coordonnées GPS du stade lorsqu'elles sont disponibles et vérifiées.
5. À défaut, utilise les coordonnées vérifiées de la ville si elles sont renseignées.
6. Si aucune coordonnée vérifiée n'est disponible, ignore la prévision et consigne `LOCATION_NOT_VERIFIED`.
7. Interroge Open-Meteo au créneau horaire du coup d'envoi et enregistre le résultat dans `data/processed/weather/{provider_match_id}.json`.

### Référentiel géographique

Le référentiel `data/reference/stadiums.json` est un fichier JSON statique. Il couvre les 290 clubs rencontrés dans les historiques PitchAPI. Les noms de stade sont confirmés par les détails des matchs à domicile PitchAPI. À la dernière mise à jour, 79 clubs sur 290 disposent de coordonnées GPS de stade vérifiées ; 211 restent sans coordonnées vérifiées et ne déclenchent donc pas de prévision météo. Le bilan détaillé est conservé dans `data/processed/stadium_coordinates_import_report.json`.

Sources géographiques utilisées pour les coordonnées :
- WorldSoccerStadiums : base statique de stades avec latitude/longitude.
- palomaval/football : association club/stade/ville/pays, utilisée pour confirmer certaines correspondances et les changements de nom du même stade.
- Les sources, le nom du stade dans la source et la méthode de rapprochement sont conservés dans `location_source` pour chaque club.

Aucune dépendance à Wikidata ni aucun appel de géocodage n'est utilisé par le collecteur météo ou par l'application. Les coordonnées sont versionnées dans le JSON.

### Priorité et fiabilité de la localisation

1. `stadium_coordinates` : localisation précise du stade, à privilégier.
2. `city_coordinates` : approximation géographique de la ville, à utiliser uniquement si le stade n'est pas géolocalisé.
3. Aucune coordonnée vérifiée : pas de requête météo.

Le relevé conserve `location_source` (`stadium` ou `city`) et les références du fournisseur. La localisation correspond au stade habituel du club recevant ; les terrains neutres et les délocalisations doivent être contrôlés séparément.

### Conservation et limites

- J-7 : création de la première prévision.
- J-2 : actualisation de la prévision à l'approche du match.
- Lorsque PitchAPI confirme le match dans le flux `played`, la dernière prévision est archivée dans l'historique sous `weather.forecast`, puis le fichier temporaire est supprimé.
- Les prévisions ne sont pas des observations météo réelles.

Le rapport est `data/processed/weather/collection-report.json`. Open-Meteo est utilisé sans clé pour l'usage non commercial du projet, avec attribution CC BY 4.0. Une prévision J-7 reste indicative et peut évoluer fortement ; J-2 est plus proche du match mais demeure une prévision.


## 6. Référentiel géographique des clubs

Le fichier statique `data/reference/stadiums.json` couvre 290 clubs issus des historiques PitchAPI. Au 14 novembre 2026, 79 clubs disposent de coordonnées de stade vérifiées et 19 disposent de coordonnées de ville vérifiées comme solution de repli ; 192 restent sans coordonnées exploitables. Le collecteur météo utilise d'abord les coordonnées du stade, puis celles de la ville. Les coordonnées de ville sont des approximations et ne doivent pas être interprétées comme la position exacte de la pelouse.

Les imports ponctuels sont documentés dans `data/processed/stadium_coordinates_import_report.json` et `data/processed/city_coordinates_import_report.json`. Aucun géocodage n'est effectué à l'exécution et aucune dépendance à Wikidata n'est utilisée.
