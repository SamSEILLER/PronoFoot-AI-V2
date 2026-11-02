# Architecture et explication du code

Ce document décrit la chaîne de collecte des matchs PitchAPI et des cotes Unibet via Odds-API.io.

## 1. Vue d'ensemble

PitchAPI
   |
   +--> data/raw/pitchapi/ ---------> data/processed/matches/
   |
   +--> data/raw/pitchapi_future/ --> data/processed/matches_future/
                                           |
                                           v
                                Filtre strict 48 heures
                                           |
                                           v
Odds-API.io /events (Unibet, pending, from/to)
                                           |
                                           v
                          Rapprochement compétition,
                          équipes et coup d'envoi
                                           |
                                           v
                           /odds/multi par lots de 10
                                           |
                            +--------------+--------------+
                            |                             |
                            v                             v
                 data/raw/odds-api/          data/processed/odds/unibet/
                            |                             |
                            +--------------+--------------+
                                           |
                                           v
                                  commit dans main

## 2. Matchs PitchAPI

Fichier de configuration : config/competitions.json.

Le dépôt suit 11 compétitions. Les matchs passés et futurs sont récupérés par le client PitchAPI existant, puis stockés dans des fichiers distincts. Le flux played confirme le passage vers l'historique ; la date seule ne déclenche pas ce transfert.

## 3. Client PitchAPI

Fichier : src/pronofoot/pitchapi.py.

PitchAPIClient centralise l'authentification, les requêtes HTTPS, les délais d'attente et la validation des réponses PitchAPI. Le collecteur Odds API ne réinterroge pas ce client : il réutilise les matchs futurs déjà versionnés dans le dépôt.

## 4. Collecte des cotes Unibet

### Client API

Fichier : src/pronofoot/odds_api.py.

OddsAPIClient :
- utilise la base https://api.odds-api.io/v3 ;
- transmet la clé ODDS_API_KEY comme paramètre d'authentification, sans la journaliser ni l'enregistrer dans les fichiers ;
- expose une méthode GET JSON ;
- remonte HTTP 429 comme une erreur spécifique avec le délai Retry-After, sans relancer automatiquement la requête.

### Collecteur

Fichier : src/pronofoot/odds_collector.py.

- load_pitch_fixtures() lit les matchs futurs locaux et applique la fenêtre glissante de 48 heures.
- competition_for_event() associe un événement Odds API à une compétition configurée uniquement par alias exact.
- match_events() exige la compétition, l'ordre domicile/extérieur et un coup d'envoi distant de dix minutes maximum. Les associations ambiguës sont rejetées.
- market_line_count() compte les lignes sans transformer leur contenu.
- run_collection() fait une requête de découverte des événements, puis des appels /odds/multi par lots de dix.
- Les réponses brutes et les snapshots traités sont écrits dans des dossiers distincts.

Aucun paramètre markets n'est envoyé à /odds/multi : le collecteur demande tous les marchés renvoyés pour Unibet. Les objets de marché sont conservés tels quels, y compris leurs lignes, sélections, prix, updatedAt et champs supplémentaires.

## 5. Budget et couverture

Le budget ODDS_MAX_REQUESTS_PER_RUN vaut 20 par défaut et comprend la découverte /events. Les appels de prix sont regroupés par dix événements. Les événements non traités à cause du budget sont explicitement signalés. Après HTTP 429, aucun autre appel n'est envoyé.

Ce budget est une limite interne par exécution, pas une mesure du quota contractuel du compte. Une collecte partielle n'est jamais présentée comme complète. Une cote absente n'est ni inventée ni remplacée par un snapshot ancien.

## 6. Arborescence

data/
├── raw/
│   ├── pitchapi/
│   ├── pitchapi_future/
│   └── odds-api/YYYY-MM-DD/
└── processed/
    ├── matches/
    ├── matches_future/
    ├── collection_report.json
    └── odds/unibet/YYYY-MM-DD/

Les réponses Odds-API.io brutes sont conservées dans data/raw/odds-api/. Les snapshots normalisés et les rapports sont conservés dans data/processed/odds/unibet/.

## 7. Workflows GitHub Actions

- .github/workflows/pitchapi-historical.yml : collecte quotidienne des matchs passés et futurs.
- .github/workflows/odds-unibet-collection.yml : s'exécute après le succès de la collecte PitchAPI planifiée ou manuellement. Il ne se déclenche pas après une collecte PitchAPI manuelle.
- Les deux workflows commitent les données sur main.
- Le secret PITCHAPI_KEY est utilisé par le premier ; ODDS_API_KEY par le second.

## 8. Tests et limites

Les tests unitaires couvrent la fenêtre temporelle, le rapprochement strict, le comptage des lignes, le regroupement des événements et la conservation des marchés Unibet. Leur présence ne prouve pas qu'ils ont été exécutés sur GitHub Actions. Une première exécution réelle est nécessaire pour valider les paramètres acceptés par le compte, la couverture Unibet et les quotas effectifs.

## 9. Sécurité

- Ne jamais committer PITCHAPI_KEY ou ODDS_API_KEY.
- Ne jamais afficher une clé dans les logs.
- Les paramètres bruts sauvegardés excluent la clé API.
