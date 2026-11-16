# Architecture du moteur PronoFoot-AI V2

Le dépôt moteur collecte et prépare les données. Le dépôt `PronoFoot-AI-interface` les affiche ; il ne contacte pas directement les fournisseurs.

## Flux de données

```text
PitchAPI
  ├─ matchs passés  → data/raw/pitchapi/       → data/processed/matches/
  └─ matchs futurs  → data/raw/pitchapi_future/→ data/processed/matches_future/
                                                    │
                                                    ├─ season_stats.py → season-goals.json
                                                    └─ goal_model.py   → goal-predictions.json

matchs futurs
  → PitchAPI / compositions J-7, J-2, J-1
  → data/processed/compositions.json (PitchAPI uniquement)

matchs historiques terminés
  → PitchAPI + ESPN / rapprochement scores, statistiques et compositions
  → rapport de diagnostic historique (artifact)

matchs futurs (fenêtre 48 h)
  → Odds-API.io / Unibet
  → rapprochement strict des événements
  → snapshots bruts et normalisés
  → site-status.json
  → publication vers le dépôt d'interface
```

## Modules principaux

| Module | Responsabilité |
|---|---|
| `pitchapi.py` | Client API PitchAPI |
| `collector.py`, `normalizer.py` | Collecte, fusion et normalisation des matchs |
| `season_stats.py` | Agrégats descriptifs par compétition, saison et équipe |
| `goal_model.py` | Estimations pré-match des buts attendus (λ) |
| `odds_api.py`, `odds_collector.py` | Client et collecte des marchés Unibet |
| `status.py` | Statut de fraîcheur, couverture et qualité des sources |
| `compositions.py` | Collecte des compositions futures via PitchAPI uniquement |
| `espn_historical.py`, `espn_audit.py` | Audit ESPN et rapprochement historique ESPN / PitchAPI |
| `cli.py` | Point d'entrée de synchronisation |

## Périmètre des données

La configuration actuelle contient 12 compétitions dans `config/competitions.json`. Les saisons et les volumes effectivement collectés varient selon la compétition ; consulter les rapports et JSON générés plutôt que supposer une couverture identique.

Les matchs passés et futurs sont stockés séparément. Le passage d'un match futur à l'historique dépend de la confirmation PitchAPI `played`, pas seulement de la date prévue.

## Modèle et limites

- `season-goals.json` contient des statistiques historiques descriptives, pas des probabilités de match.
- `goal-predictions.json` contient des estimations de buts attendus (λ) produites par le modèle disponible. Une valeur estimée n'est pas une probabilité calibrée.
- Les cotes absentes restent absentes. Le statut `NO_FIXTURES` ne doit pas être interprété comme un marché à cote nulle.
- Les données brutes sont conservées séparément des données normalisées pour faciliter les audits.

## Tests

Les tests automatisés sont dans `tests/` et exécutés par `.github/workflows/tests.yml`. Ils valident le comportement couvert par les tests, pas l'exactitude des données fournisseurs, la calibration du modèle ou le rendu navigateur.

Voir [workflows.md](workflows.md), [workflow-tests-python.md](workflow-tests-python.md) et [analyse-plan.md](analyse-plan.md).
