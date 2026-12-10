# Analyse rétrospective des erreurs (EAE)

## Objectif et périmètre

Le module `pronofoot.error_analysis` analyse les snapshots pré-match immuables des moteurs spécialisés O1.5, O2.5 et BTTS. Il produit des statistiques descriptives et des listes de faux positifs/faux négatifs. Il est strictement en lecture seule vis-à-vis des prédictions et des règles de sélection.

Les moteurs spécialisés V1, V2, V2.1, V2.2 et V2.3 sont séparés par marché et version. Le moteur V1.1, archivé dans `prediction-engine-v1-1.json`, est intégré séparément sans lui attribuer de probabilité. L'archive Poisson V2 est également lue ; ses matchs ne contribuent aux performances qu'une fois un score final disponible.

## Configuration

`config/error-analysis.json` fixe le seuil minimal d'effectif pour l'interprétation descriptive, l'effectif minimal d'une tranche de calibration, les seuils des signaux d'erreur/calibration et l'inclusion de l'archive Poisson. Les alertes sont des signaux de revue, pas des diagnostics causaux. Ces paramètres ne modifient jamais les seuils de sélection des pronostics.

## Fichiers produits

- `data/processed/error-analysis-history.json` : détail normalisé des snapshots, résultats et erreurs.
- `data/processed/error-analysis-results.json` : synthèses par marché/version, comparaisons appariées, diagnostics descriptifs des critères et qualité des données.

Les mêmes fichiers sont publiés dans `SamSEILLER/PronoFoot-AI-interface/data/` pour affichage.

## Méthodes

- Un snapshot est évaluable uniquement si son horodatage est antérieur au coup d'envoi et si un résultat final valide est disponible.
- Les décisions OUI/NON sont évaluées en vrai/faux positifs et vrais/faux négatifs.
- NEUTRE et indisponible sont comptés séparément et exclus du taux de réussite binaire.
- Les comparaisons de versions sont appariées sur le même identifiant de match, le même marché et des décisions binaires disponibles.
- Brier Score, log-loss et tranches de calibration sont calculés uniquement lorsque la probabilité OUI numérique est archivée. Les fréquences historiques V1 ne sont pas assimilées à des probabilités.
- Les critères fatigue, dynamique et météo sont décrits selon les informations présentes dans le snapshot. Leur association avec les résultats n'est pas une preuve de causalité.

## Limites explicites

Les anciens snapshots ne sont pas réécrits pour inventer les critères absents. Une valeur `not_recorded` signifie que l'archive ne permet pas de vérifier le critère ; elle ne signifie pas que le critère n'a pas été utilisé. Les comparaisons sur petits échantillons restent descriptives. Le module ne modifie aucun seuil, verdict, moteur, bankroll ou recommandation de pari.

## Exécution

```bash
python -m pytest -q tests/test_error_analysis.py
python -m pronofoot.error_analysis
```

Le workflow `.github/workflows/analyze-errors.yml` lance l'analyse manuellement, après les recalculs des marchés et la synchronisation PitchAPI, ainsi que quotidiennement.
