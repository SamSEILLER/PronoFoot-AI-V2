# Architecture et explication du code

Ce document décrit l'architecture actuelle de PronoFoot-AI-V2 et le parcours des données depuis PitchAPI jusqu'au dépôt Git.

## 1. Vue d'ensemble

```text
config/competitions.json
        |
        v
Catalogue PitchAPI et validation des IDs
        |
        v
Sélection des saisons disponibles
        |
        v
data/raw/pitchapi/{slug}/{season}.json
        |
        v
Extraction et normalisation des matchs
        |
        v
Fusion par provider_match_id
        |
        v
data/processed/matches/{slug}.json
        |
        v
Commit des données dans main
```

La collecte est déclenchée manuellement par GitHub Actions. Aucun cron n'est configuré.

## 2. Configuration des compétitions

Fichier : `config/competitions.json`

Il contient le fournisseur, les 11 compétitions suivies, leurs slugs internes, les IDs PitchAPI validés et le nombre maximal de saisons demandées (3).

Le slug est un identifiant interne. Il ne doit jamais être utilisé comme ID PitchAPI. L'ID fournisseur est contrôlé à partir du catalogue réel.

## 3. Client PitchAPI

Fichier : `src/pronofoot/pitchapi.py`

`PitchAPIClient` centralise les échanges HTTP :
- `list_leagues()` récupère le catalogue ;
- `get_league_matches()` récupère les matchs d'une ligue et d'une saison ;
- `get_json()` gère la requête, l'authentification, le délai maximal et la validation de la réponse.

La clé est lue dans la variable d'environnement `PITCHAPI_KEY`. Aucune requête n'est déclenchée à l'import du module.

## 4. Collecte et persistance

Fichier : `src/pronofoot/collector.py`

- `resolve_competition_catalogue()` valide la correspondance entre la configuration et le catalogue.
- `select_latest_seasons()` sélectionne les saisons les plus récentes.
- `extract_match_records()` extrait les objets match.
- `save_season_payload()` écrit la réponse fournisseur complète.
- `save_normalized_matches()` normalise puis fusionne les matchs existants.
- `merge_normalized_records()` déduplique par `provider_match_id`, en remplaçant l'enregistrement existant par la version reçue lors de la collecte.

Les réponses brutes sont stockées dans `data/raw/pitchapi/{slug}/{season}.json`. Les saisons sont des fichiers distincts. Une nouvelle collecte remplace le fichier brut de la saison correspondante par la réponse la plus récente, sans supprimer les autres saisons.

Les données normalisées sont stockées dans `data/processed/matches/{slug}.json`, avec un fichier par compétition. Les matchs déjà présents sont conservés s'ils ne sont pas renvoyés dans la collecte. Les matchs sans identifiant fournisseur ne peuvent pas être dédupliqués et restent distincts.

## 5. Normalisation

Fichier : `src/pronofoot/normalizer.py`

Chaque match normalisé contient notamment les identifiants du match et de la compétition, les équipes, la date et l'heure UTC, le score, le statut, la saison et le chemin de la réponse brute. Le champ `provider_record` conserve l'objet fournisseur original.

Les valeurs absentes ne doivent pas être inventées : elles restent nulles.

## 6. Arborescence des données

```text
data/
├── raw/
│   └── pitchapi/
│       ├── gb-premier-league/
│       │   ├── 2024-2025.json
│       │   └── ...
│       └── ...
└── processed/
    ├── matches/
    │   ├── gb-premier-league.json
    │   └── ...
    └── collection_report.json
```

Les données brutes et normalisées sont séparées. Elles sont versionnées dans Git, directement dans l'arborescence du dépôt. Aucun fichier ZIP ou archive de données n'est utilisé.

## 7. Workflows et conservation

Le workflow de bootstrap importe une fois les fichiers de l'artifact validé du 2 novembre 2026. Il vérifie les 32 fichiers bruts, les 11 fichiers normalisés, le rapport de 11 compétitions et le total de 8 172 matchs avant de committer.

Le workflow de collecte ordinaire :
1. récupère la branche `main`, donc les données déjà versionnées ;
2. exécute la collecte PitchAPI ;
3. met à jour les fichiers bruts des saisons collectées ;
4. fusionne les matchs normalisés avec les fichiers existants ;
5. commit les JSON modifiés sur `main` ;
6. publie également un artifact de diagnostic conservé 30 jours.

Le workflow utilise `contents: write`. La concurrence est contrôlée afin d'éviter deux collectes ou un bootstrap simultanés.

## 8. Tests et limites

Le dossier `tests/` contient des tests unitaires sur la normalisation, la sélection des saisons et la persistance. La modification des workflows ne prouve pas que ces tests ont été exécutés. Leur statut doit être vérifié dans GitHub Actions après le commit.

La collecte du 2 novembre 2026 a produit 8 172 matchs sur 11 compétitions. L'audit indépendant a confirmé la cohérence interne des fichiers et la correspondance brute/normalisée, mais pas l'exhaustivité absolue de PitchAPI. Quatre rencontres portent le statut `awarded` et doivent rester distinguées des résultats sportifs ordinaires dans les analyses futures.

## 9. Sécurité

- Ne jamais committer la clé PitchAPI.
- Fournir `PITCHAPI_KEY` uniquement comme secret GitHub Actions.
- Ne jamais afficher la valeur du secret dans les logs.
- Ne pas ajouter de collecte planifiée sans validation explicite.
