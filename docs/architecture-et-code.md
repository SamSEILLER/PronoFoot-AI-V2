# Architecture et explication du code

Ce document décrit le flux des matchs passés et futurs depuis PitchAPI jusqu'au dépôt Git.

## 1. Vue d'ensemble

```text
config/competitions.json (match_futur)
        |
        v
Catalogue PitchAPI et validation des IDs
        |
        v
Sélection des 3 saisons récentes
        |
        +------------------------------+
        |                              |
        v                              v
status=played                    status=upcoming
        |                              |
        v                              v
data/raw/pitchapi/               data/raw/pitchapi_future/
        |                              |
        v                              v
data/processed/matches/          data/processed/matches_future/
        |                              |
        +--------------+---------------+
                       |
                       v
         commit des JSON dans main
```

La synchronisation est lancée manuellement ou automatiquement chaque jour à 02:00, heure de Paris.

## 2. Configuration

Fichier : `config/competitions.json`

Il contient les 11 compétitions suivies, leurs slugs internes, les IDs PitchAPI validés et la limite de saisons. Le booléen `match_futur` active ou désactive les appels `status=upcoming`. Il vaut actuellement `true`.

Le slug est un identifiant interne. Il ne doit jamais être utilisé comme ID PitchAPI. L'ID fournisseur est contrôlé à partir du catalogue réel.

## 3. Client PitchAPI

Fichier : `src/pronofoot/pitchapi.py`

`PitchAPIClient` centralise les échanges HTTP :
- `list_leagues()` récupère le catalogue ;
- `get_league_matches()` récupère les matchs d'une ligue, d'une saison et d'un statut (`played` ou `upcoming`) ;
- `get_json()` gère la requête, l'authentification, le délai maximal et la validation de la réponse.

Aucun nouveau fournisseur ni endpoint n'a été ajouté : les deux catégories utilisent la route de matchs existante avec un statut différent.

## 4. Classement et transfert des matchs

Le flux `played` est la source d'autorité pour l'historique. Un match est classé `past` lorsqu'il est renvoyé par ce flux, et non simplement parce que son heure de coup d'envoi initial est passée. Cela évite de classer prématurément une rencontre reportée ou encore en cours.

Le flux `upcoming` actualise le calendrier futur. Lorsqu'un identifiant `provider_match_id` apparaît dans `played`, l'entrée est mise à jour dans l'historique puis retirée du fichier futur.

Un match absent du flux `upcoming` n'est pas supprimé automatiquement : il peut avoir été reporté, suspendu ou temporairement omis par le fournisseur. Il reste conservé jusqu'à confirmation dans `played`.

## 5. Collecte et persistance

Fichier : `src/pronofoot/collector.py`

- `resolve_competition_catalogue()` valide les correspondances ;
- `select_latest_seasons()` sélectionne les saisons les plus récentes ;
- `extract_match_records()` extrait les objets match ;
- `save_season_payload()` écrit les réponses brutes ;
- `save_normalized_matches()` fusionne les matchs passés ;
- `sync_future_matches()` actualise les matchs futurs et retire ceux confirmés dans `played` ;
- `merge_normalized_records()` déduplique par identifiant fournisseur.

Les matchs normalisés sans identifiant fournisseur restent distincts car ils ne peuvent pas être dédupliqués de façon fiable.

## 6. Normalisation

Fichier : `src/pronofoot/normalizer.py`

Chaque match normalisé contient notamment :
- `provider_match_id` et `match_id` ;
- `match_category` (`past` ou `future`) ;
- la compétition, la saison et les équipes ;
- la date, l'heure UTC, le score et le statut fournis ;
- `raw_file`, le chemin vers la réponse brute ;
- `provider_record`, l'objet fournisseur original.

Les valeurs absentes ne sont pas inventées : elles restent nulles.

## 7. Arborescence des données

```text
data/
├── raw/
│   ├── pitchapi/                 # Réponses des matchs passés
│   └── pitchapi_future/          # Réponses des matchs à venir
└── processed/
    ├── matches/                  # Un JSON historique par compétition
    ├── matches_future/           # Un JSON futur par compétition
    └── collection_report.json
```

Les fichiers bruts et normalisés sont séparés, de même que les catégories passées et futures. Les données sont versionnées directement dans Git sur `main`, sans archive ZIP.

## 8. Automatisation GitHub Actions

Le workflow `.github/workflows/pitchapi-historical.yml` :
1. est déclenchable manuellement ;
2. est planifié à 00:00 et 01:00 UTC, puis contrôle le fuseau `Europe/Paris` pour ne lancer la collecte qu'à 02:00 heure locale ;
3. récupère les fichiers déjà versionnés dans `main` ;
4. collecte les statuts `played` et, si `match_futur=true`, `upcoming` ;
5. met à jour les fichiers et le rapport ;
6. commit les JSON modifiés sur `main` ;
7. publie un artifact de diagnostic conservé 30 jours.

GitHub Actions peut retarder un événement planifié : l'horaire cible est 02:00, sans garantie de démarrage à la minute exacte. Le workflow utilise le secret `PITCHAPI_KEY` et la permission `contents: write`.

## 9. Tests et limites

Le dossier `tests/` contient des tests unitaires pour la normalisation, la sélection des saisons, la persistance et le transfert des matchs futurs. Le commit du code ne prouve pas que les tests ont été exécutés : leur statut devra être confirmé par une exécution GitHub Actions.

La source PitchAPI reste la référence du statut. La date seule ne déclenche pas un transfert. La cohérence interne des fichiers ne prouve pas l'exhaustivité absolue des données fournisseur.

## 10. Sécurité

- Ne jamais committer la clé PitchAPI.
- Fournir `PITCHAPI_KEY` uniquement comme secret GitHub Actions.
- Ne jamais afficher la valeur du secret dans les logs.
