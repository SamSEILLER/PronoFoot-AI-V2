# Versions du moteur de pronostic

## V1 — référence (23 novembre 2026)

- Identifiant : v1
- Commit de référence initiale : ab9f804b89849100f08b72f6c64be68287b57d37
- État du dépôt au gel de l’archive : 6fcc7318669cdd143cc65aa37410fa0f6f43ce09
- Aucun modèle xG ou Poisson n’est utilisé pour les critères de sélection V1.
- Marchés archivés : +1,5 buts, +2,5 buts et BTTS, selon les fréquences historiques.
- Fenêtre : jusqu’aux 10 derniers matchs valides strictement antérieurs au match à prédire.
- Filtrage : même compétition et même saison.
- Minimum : 5 matchs valides par équipe pour la classification descriptive.
- Snapshots conservés; les prédictions archivées ne sont pas recalculées. Les scores finaux sont complétés à mesure de leur disponibilité.

Archive publique : `data/prediction-history-v1.json` dans le dépôt PronoFoot-AI-interface.

Les moteurs V2 et V3 sont retirés. Ils seront reconstruits ultérieurement; aucune version de remplacement n’est active.
