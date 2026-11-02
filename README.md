# PronoFoot-AI-V2

Socle de collecte et de normalisation des matchs de football via PitchAPI.

## Périmètre actuel

- 11 compétitions configurées dans `config/competitions.json`.
- Jusqu'aux trois dernières saisons disponibles par compétition.
- Matchs passés et matchs à venir stockés séparément.
- Réponses brutes et matchs normalisés conservés dans des dossiers distincts.
- Aucun nouveau fournisseur ni endpoint externe ajouté.
- Les données sont versionnées directement sur `main`.

## Configuration

Le paramètre `match_futur` de `config/competitions.json` contrôle la récupération des rencontres à venir :

- `true` : récupération PitchAPI `status=upcoming`.
- `false` : désactivation de cette récupération ; les fichiers futurs déjà présents sont conservés.

## Stockage

- `data/raw/pitchapi/{slug}/{season}.json` : réponses brutes des matchs passés.
- `data/processed/matches/{slug}.json` : matchs passés normalisés.
- `data/raw/pitchapi_future/{slug}/{season}.json` : réponses brutes des matchs futurs.
- `data/processed/matches_future/{slug}.json` : matchs futurs normalisés.
- `data/processed/collection_report.json` : rapport de synchronisation.

Chaque match normalisé porte `match_category` (`past` ou `future`) et son identifiant fournisseur `provider_match_id`.

## Passage d'un match futur vers l'historique

Le flux PitchAPI `played` confirme qu'un match doit être classé dans l'historique. La synchronisation actualise alors son entrée historique et retire son identifiant du fichier futur. La date seule ne suffit pas : un match reporté ou dont le statut est incertain n'est pas supprimé uniquement parce que son horaire initial est passé. Les matchs absents du flux `upcoming` sont conservés jusqu'à confirmation dans `played`.

## Workflows GitHub Actions

- **Synchronisation quotidienne des matchs PitchAPI** : exécution automatique chaque jour à 02:00, heure de Paris, et lancement manuel possible. Elle met à jour les matchs passés et, si `match_futur=true`, les matchs à venir ; les JSON modifiés sont versionnés sur `main`.
- **Audit catalogue PitchAPI** : lancement manuel ; publie le catalogue et son rapport dans un artifact temporaire sans modifier `main`.

Le stockage historique est déjà initialisé dans `main`. Consulter [la documentation des workflows](docs/workflows.md) pour les étapes de lancement, les contrôles et les détails de planification.

## Architecture

- `src/pronofoot/pitchapi.py` : client REST PitchAPI existant.
- `src/pronofoot/collector.py` : résolution du catalogue, fusion et persistance.
- `src/pronofoot/normalizer.py` : normalisation commune des matchs.
- `src/pronofoot/cli.py` : synchronisation des matchs passés et futurs.
- `tests/` : tests automatisés.
