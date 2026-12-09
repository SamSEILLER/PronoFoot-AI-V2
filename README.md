# PronoFoot-AI-V2

Socle de collecte et de normalisation des matchs de football via PitchAPI et des cotes via Odds-API.io.

## Périmètre actuel

- 12 compétitions configurées dans config/competitions.json.
- Jusqu'aux trois dernières saisons disponibles par compétition.
- Matchs passés et matchs à venir stockés séparément.
- Cotes pré-match du bookmaker Unibet pour les rencontres des prochaines 48 heures.
- Prévisions météo Open-Meteo : collecte à J-7, remplacement à J-2, puis archivage de la dernière prévision dans l'historique du match après confirmation PitchAPI du statut joué.
- Réponses brutes et données normalisées conservées dans des dossiers distincts.
- Les données sont versionnées directement sur main.

## Configuration des matchs

Le paramètre match_futur de config/competitions.json contrôle la récupération des rencontres à venir :

- true : récupération PitchAPI status=upcoming.
- false : désactivation de cette récupération ; les fichiers futurs déjà présents sont conservés.

## Collecte des cotes Unibet

Le collecteur Odds-API.io réutilise les matchs futurs déjà stockés dans V2. Il filtre les coups d'envoi sur les 48 prochaines heures, demande uniquement Unibet et récupère tous les marchés et toutes les lignes renvoyés, sans filtre de marchés.

Pour limiter le quota, il effectue une découverte d'événements, puis regroupe les demandes de prix par lots de dix via /v3/odds/multi. Le budget par exécution est fixé à 20 requêtes (découverte comprise). Un HTTP 429 provoque l'arrêt immédiat des appels restants. Détails : [Collecte des cotes Unibet](docs/odds-unibet.md) et [Collecte météo Open-Meteo](docs/open-meteo-weather.md).

## Stockage

- data/raw/pitchapi/{slug}/{season}.json : réponses brutes des matchs passés.
- data/processed/matches/{slug}.json : matchs passés normalisés.
- data/raw/pitchapi_future/{slug}/{season}.json : réponses brutes des matchs futurs.
- data/raw/pitchapi_dates/YYYY-MM-DD.json : réponses brutes quotidiennes de l'endpoint PitchAPI par date.
- data/processed/pitchapi-incremental-state.json : curseur de la dernière date synchronisée avec succès.
- data/processed/matches_future/{slug}.json : matchs futurs normalisés.
- data/processed/collection_report.json : rapport de synchronisation PitchAPI.
- data/processed/goal-predictions.json : estimations pré-match des buts attendus (λ domicile/extérieur), calculées uniquement à partir des matchs antérieurs de la même compétition et saison.
- data/processed/site-status.json : statut de fraîcheur et de qualité PitchAPI / Odds-API.
- data/raw/odds-api/{date}/ : réponses brutes Odds-API.io.
- data/processed/odds/unibet/{date}/ : snapshots et rapports de cotes Unibet.

Chaque match normalisé porte match_category (past ou future) et son identifiant fournisseur provider_match_id.

## Passage d'un match futur vers l'historique

Le flux PitchAPI played confirme qu'un match doit être classé dans l'historique. Après initialisation ou réparation ciblée des seules saisons absentes/incomplètes, la synchronisation quotidienne interroge l'endpoint documenté `/v1/date/{date}?status=played` : elle récupère les résultats des derniers jours, filtre les compétitions configurées, puis fusionne les entrées par identifiant fournisseur. Le curseur est avancé uniquement après récupération et fusion réussies de toutes les dates. Une fenêtre de recouvrement de 7 jours permet de capter les résultats publiés en retard ; au premier lancement, 14 jours sont balayés. Les saisons historiques déjà complètes ne sont plus retéléchargées intégralement. La collecte `upcoming` reste séparée pour les fixtures. La date seule ne suffit pas : un match reporté ou dont le statut est incertain n'est pas supprimé uniquement parce que son horaire initial est passé.

## Workflows GitHub Actions

- **Synchronisation des matchs PitchAPI** : exécution automatique chaque jour à 01:00 UTC (02:00 à Paris en hiver, 03:00 en été), et lancement manuel possible. Elle initialise uniquement les saisons passées absentes/incomplètes, puis utilise la synchronisation incrémentale par date pour les résultats récents ; elle actualise séparément les fixtures de la saison courante. Les snapshots datés et le curseur sont versionnés sur `main`.
- **Collecte des cotes - matchs prochaines 48H** : démarre automatiquement après la fin de la synchronisation PitchAPI ; collecte Unibet et commit les snapshots bruts et traités sur `main`.
- **Collecte météo Open-Meteo** : se déclenche après la fin du workflow Odds (ou manuellement). Elle crée une prévision temporaire à J-7, la remplace à J-2, puis transfère la dernière prévision dans l'historique du match lorsque PitchAPI confirme son statut joué.
- **Publication des données vers le site public** : étape déclenchée après la collecte des compositions PitchAPI, ou manuellement. Elle publie les JSON de calendrier, classements, forme, confrontations, statistiques de saison, buts attendus, cotes, météo, compositions et statut. Requiert `PUBLIC_INTERFACE_TOKEN` avec droit `Contents: Read and write` sur le dépôt public.
- **Audit catalogue PitchAPI** : lancement manuel ; publie le catalogue et son rapport dans un artifact temporaire sans modifier `main`.
- **Compositions d'équipe** : PitchAPI est l'unique source active ; collecte quotidienne après la météo dans la chaîne automatisée.

La publication centrale régénère les vues publiques à partir des données versionnées dans V2, puis synchronise le dépôt du site. Elle ne déclenche aucune collecte et n'appelle aucun fournisseur de données. Le stockage historique est déjà initialisé dans `main`. Consulter [la documentation des workflows](docs/workflows.md), [la collecte Unibet](docs/odds-unibet.md) et [l'audit de l'étape 1 de l'onglet Analyse](docs/analysis-season-goals.md).

## Moteurs de pronostic

La reconstruction se fait par marché, avec des moteurs indépendants pour Over 1.5 (O15), Over 2.5 (O25) et BTTS.

- [Spécification O15 V1](docs/o15-v1.md).
- [Spécification O15 V2](docs/o15-v2.md).
- [Spécification O15 V2.1](docs/o15-v2-1.md) : base O15 V2 + repos/fatigue uniquement.
- [Spécification O15 V2.2](docs/o15-v2-2.md) : base O15 V2 + DYNAMIQUE DES ÉQUIPES uniquement, sans repos ni fatigue.
- [Spécification O15 V2.3](docs/o15-v2-3.md) : base O15 V2 + MÉTÉO uniquement, diagnostic qualitatif sans pondération non validée.
- [Spécification O25 V2](docs/o25-v2.md) : socle Poisson indépendant, seuil OUI de 70 %.
- [Spécification O25 V2.1](docs/o25-v2-1.md) : base O25 V2 + repos/fatigue uniquement.
- [Spécification O25 V2.2](docs/o25-v2-2.md) : base O25 V2 + DYNAMIQUE DES ÉQUIPES uniquement, seuil O25 conservé à 70 %.
- [Spécification O25 V2.3](docs/o25-v2-3.md) : base O25 V2 + MÉTÉO uniquement, diagnostic qualitatif sans pondération, seuil O25 conservé à 70 %.
- [Spécification BTTS V2.2](docs/btts-v2-2.md) : base BTTS V2 + DYNAMIQUE DES ÉQUIPES uniquement, seuil BTTS conservé à 70 %.
- [Spécification BTTS V2.3](docs/btts-v2-3.md) : base BTTS V2 + MÉTÉO uniquement, diagnostic qualitatif sans pondération, seuil BTTS conservé à 70 %.
- `src/pronofoot/over_1_5_v2_3.py` génère le moteur météo indépendant.
- `src/pronofoot/over_1_5_v2_1.py` et `src/pronofoot/over_1_5_v2_2.py` génèrent les deux variantes indépendantes.
- `config/o15-v2-1.json` et `config/o15-v2-2.json` portent leurs configurations respectives.
- `src/pronofoot/over_1_5_v1.py` : probabilité dédiée au marché Over 1.5 et sélection par seuil configurable.
- `config/o15-v1.json` : seuil initial de sélection et historique minimal.
- `data/processed/o15-v1-predictions.json` : sortie O15 V1 publiée.

Les probabilités O15 V1 sont explicitement non calibrées. Le seuil initial est provisoire et ne constitue pas une garantie de réussite ou de rentabilité.

## Architecture

- src/pronofoot/pitchapi.py : client REST PitchAPI.
- src/pronofoot/collector.py : résolution du catalogue, fusion et persistance des matchs.
- src/pronofoot/normalizer.py : normalisation des matchs.
- src/pronofoot/cli.py : orchestration du bootstrap contrôlé, de la synchronisation incrémentale et des fixtures.
- src/pronofoot/incremental.py : collecte des résultats par date, fusion idempotente et gestion du curseur.
- src/pronofoot/season_stats.py : statistiques de saison et caractéristiques pré-match sans fuite temporelle.
- src/pronofoot/goal_model.py : modèle de buts attendus et export JSON des matchs futurs.
- src/pronofoot/odds_api.py : client REST Odds-API.io.
- src/pronofoot/odds_collector.py : collecte Unibet, rapprochement, budget et persistance des snapshots.
- src/pronofoot/weather_collector.py : résolution des lieux météo depuis le stade habituel du club et le référentiel séparé des lieux spécifiques de match vérifiés, puis collecte Open-Meteo à J-7/J-2.
- src/pronofoot/compositions.py : collecte des compositions PitchAPI et génération du jeu public sans mélange de fournisseurs.
- tests/ : tests automatisés.

## Secrets

Configurer PITCHAPI_KEY et ODDS_API_KEY dans Settings → Secrets and variables → Actions du dépôt privé. Ne jamais enregistrer les valeurs des secrets dans Git.


## Amélioration des prédictions

Consulter la [feuille de route d'amélioration des prédictions](docs/roadmap-amelioration-predictions.md) et le [laboratoire de backtest — Phase 1](docs/backtest-lab.md). L'audit automatisé en lecture seule s'exécute avec `python -m pronofoot.backtest_lab`.


## Règles de décision NON

Les seuils communs des verdicts NON pour les moteurs V1/V1.1 et V2/V2.x sont documentés dans [docs/regles-selection-non.md](docs/regles-selection-non.md).
