# Architecture et explication du code

Ce document décrit le fonctionnement du code présent dans le dépôt. Il explique ce qui est déjà implémenté et distingue ces fonctions de la collecte réelle, qui n'est pas encore automatisée.

## 1. Vue d'ensemble

Le projet suit une chaîne en plusieurs étapes :

```text
config/competitions.json
        |
        v
Catalogue PitchAPI
        |
        v
Rapprochement des compétitions et IDs fournisseur
        |
        v
Sélection des saisons disponibles
        |
        v
Réponses brutes JSON
        |
        v
Extraction et normalisation des matchs
        |
        v
JSON normalisés
```

Les fonctions de sélection, de transformation et de sauvegarde sont présentes. En revanche, aucun programme ne lance actuellement toute cette chaîne automatiquement.

## 2. Configuration des compétitions

Fichier : `config/competitions.json`

Il contient :
- le fournisseur de données (`pitchapi`) ;
- les 11 compétitions suivies ;
- leur nom, pays et slug interne ;
- le nombre maximal de saisons souhaitées (3).

Le slug est un identifiant interne au projet. Il ne doit pas être utilisé comme ID PitchAPI. L'ID fournisseur doit être récupéré depuis le catalogue.

## 3. Client PitchAPI

Fichier : `src/pronofoot/pitchapi.py`

La classe `PitchAPIClient` centralise les échanges HTTP :

- `list_leagues()` demande le catalogue des compétitions ;
- `get_league_matches(league_id, season, status)` demande les matchs d'une ligue pour une saison ;
- `get_json()` construit la requête, applique l'authentification, vérifie le statut HTTP et valide la forme générale de la réponse.

La clé est lue depuis la variable d'environnement `PITCHAPI_KEY`. Le client utilise HTTPS et un délai maximal configurable. Les réponses doivent être des objets JSON contenant `data`, ou une erreur fournisseur.

Le client ne déclenche aucune requête à son importation : une requête n'est envoyée que lorsqu'une de ses méthodes est appelée.

## 4. Gestion des erreurs

Fichier : `src/pronofoot/errors.py`

La classe `PitchAPIError` représente les erreurs liées à la communication ou aux réponses de PitchAPI. Elle permet de distinguer ces erreurs des erreurs de validation ou de programmation ordinaires.

## 5. Collecte et préparation des données

Fichier : `src/pronofoot/collector.py`

Ce module contient des fonctions réutilisables :

- `resolve_competition_catalogue()` associe une compétition configurée à une entrée du catalogue à partir du nom ou d'un alias déclaré. Les correspondances absentes ou ambiguës ne reçoivent aucun ID.
- `select_latest_seasons()` trie les saisons et sélectionne les plus récentes dans la limite demandée.
- `extract_match_records()` extrait les matchs de la réponse et refuse les listes contenant des éléments inattendus au lieu de les ignorer silencieusement.
- `save_season_payload()` archive la réponse fournisseur complète avec la compétition, la saison et la date de collecte.
- `save_normalized_matches()` normalise les matchs puis fusionne les données existantes.
- `merge_normalized_records()` remplace une entrée existante lorsqu'un ID fournisseur identique est retrouvé ; les éléments sans ID sont conservés séparément.

Les réponses brutes sont prévues dans `data/raw/pitchapi/{slug}/{season}.json`. Le caractère slash des saisons est remplacé dans le nom du fichier pour éviter de créer des sous-dossiers involontaires.

Les données normalisées sont prévues dans `data/processed/matches/{slug}.json`.

## 6. Normalisation des matchs

Fichier : `src/pronofoot/normalizer.py`

`normalize_match()` construit un objet commun contenant notamment :

- identifiants du match et de la compétition ;
- nom et identifiant des équipes ;
- date et heure UTC ;
- score ;
- statut du match ;
- saison et chemin du fichier brut.

Le champ `provider_record` conserve l'objet d'origine intégral. Cette précaution évite de perdre des champs fournisseur qui ne sont pas encore exploités par le modèle.

La normalisation ne doit pas inventer les valeurs absentes : les champs indisponibles restent à `null` (ou `None` côté Python).

## 7. Tests

Le dossier `tests/` contient des tests unitaires pour vérifier les transformations, la sélection des saisons, l'extraction et la persistance.

Ces tests ne remplacent pas une validation de l'API réelle. Ils doivent être exécutés dans l'environnement distant de test qui sera défini pour le projet. À ce stade, leur exécution n'est pas attestée.

## 8. Sécurité et environnement d'exécution

- Ne jamais committer une vraie clé API.
- Fournir `PITCHAPI_KEY` comme secret à l'environnement distant.
- Ne pas placer de données brutes sensibles ou volumineuses dans Git.
- Les fichiers de données générés sont ignorés par les règles de `.gitignore`.
- Aucun workflow GitHub Actions ni autre service distant de lancement n'est encore configuré.

## 9. Ce qui reste à valider

Avant une collecte réelle :

1. vérifier le contrat actuel de l'API et son authentification ;
2. tester une requête limitée au catalogue ;
3. vérifier le mapping exact des 11 compétitions ;
4. comparer les saisons retournées avec le périmètre demandé ;
5. exécuter les tests automatisés ;
6. seulement ensuite, demander une validation explicite avant la collecte historique.

**État actuel :** socle de code présent ; collecte complète automatisée et exécution distante non configurées.
