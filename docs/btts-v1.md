# BTTS V1 — fréquence historique des deux équipes marquent

## Règle de sélection

- Marché : BTTS Oui, défini par au moins un but marqué par chacune des deux équipes.
- Seuil initial : **70 %**, indépendant des seuils O15 et O25.
- Équipe recevante : tous les matchs terminés antérieurs joués à domicile.
- Équipe visiteuse : tous les matchs terminés antérieurs joués à l'extérieur.
- Périmètre strict : même compétition et même saison.
- Les matchs au même coup d'envoi ou postérieurs sont exclus.
- Minimum : 2 matchs pour l'équipe à domicile sur ses matchs à domicile, et 2 matchs pour l'équipe visiteuse sur ses matchs à l'extérieur.

La fréquence BTTS de chaque équipe est calculée comme le nombre de matchs où les deux équipes ont marqué divisé par le nombre de matchs admissibles. La moyenne arithmétique des deux fréquences est conservée à titre informatif, mais ne suffit jamais à valider un match. Règle normale : les deux fréquences doivent atteindre au moins 70 %. Exception : si l'une dépasse strictement 90 %, l'autre doit être au moins égale à 60 %.

## Interprétation et limites

Les valeurs sont des **fréquences historiques**, pas des probabilités prédictives. Le seuil de 70 % est un filtre de sélection et non une performance démontrée. Le moteur ne calcule ni probabilité calibrée, ni cote juste, ni value. Aucun modèle de Poisson n'est utilisé.

## Données et exécution

- Historique : `data/processed/matches/*.json`.
- Fixtures : `data/processed/goal-predictions.json` (identité, compétition, saison, coup d'envoi, équipes).
- Configuration : `config/btts-v1.json`.
- Sortie : `data/processed/btts-v1-predictions.json`.
- Commande : `python -m pronofoot.btts_v1`.

Le chargement de l'historique réutilise le lecteur commun validé par O15 V1. La sortie expose les effectifs, occurrences BTTS Oui, fréquences domicile/extérieur, moyenne informative, règle appliquée et indicateurs de qualité.

Aucune cote n'est requise ni calculée. Les critères météo, repos, absences et compositions ne sont pas injectés dans cette version.
