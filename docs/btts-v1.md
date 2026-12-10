# BTTS V1 — fréquence historique de buts marqués par chaque équipe

## Explication simple

**Attention : le BTTS V1 actuel ne mesure pas le BTTS classique.** Il mesure séparément si chaque équipe marque au moins un but dans ses matchs correspondant à son lieu de jeu.

Pour un match à venir :
- pour l'équipe qui reçoit, on examine ses anciens matchs joués à domicile et on vérifie si cette équipe a marqué au moins un but ;
- pour l'équipe visiteuse, on examine ses anciens matchs joués à l'extérieur et on vérifie si cette équipe a marqué au moins un but ;
- le but de l'adversaire n'a aucune importance pour ce calcul.

Exemples pour l'équipe évaluée : 2-0, 1-1 et 3-2 sont positifs si elle a marqué ; 0-1 et 0-0 sont négatifs si elle n'a pas marqué.

## Méthode de calcul

Pour chaque côté, le moteur calcule :

**Fréquence de buts marqués = nombre d'anciens matchs où l'équipe a marqué au moins un but ÷ nombre total de matchs historiques admissibles × 100.**

Exemple : si l'équipe a marqué dans 8 de ses 10 matchs à domicile admissibles, sa fréquence est de 80 %.

Le verdict est calculé à partir de la moyenne arithmétique des deux fréquences de buts marqués (recevant à domicile et visiteur à l’extérieur).

## Règle de sélection

- Marché technique : `team_to_score` (équipe évaluée marque au moins un but).
- **OUI** : moyenne arithmétique des deux fréquences de buts marqués ≥ **75 %**.
- **NON** : moyenne arithmétique strictement < **50 %**.
- **NEUTRE** : moyenne ≥ **50 %** et < **75 %** lorsque le OUI n’est pas validé.
**Minimum : 2 matchs par équipe ; maximum : 10 matchs par équipe.**

## Périmètre et chronologie

Le moteur utilise **au maximum les 10 matchs historiques admissibles les plus récents** dans la même compétition et la même saison, séparément pour chaque équipe et son lieu de jeu : domicile pour le recevant, extérieur pour le visiteur. Les matchs sont triés du plus récent au plus ancien avant de retenir les dix premiers. Si moins de dix matchs sont disponibles, tous les matchs admissibles sont utilisés, à condition de respecter le minimum de 2 matchs par côté.

Les matchs au même coup d'envoi ou postérieurs sont exclus. Seuls les matchs terminés avec des scores valides sont pris en compte. Le périmètre est strictement limité à la même compétition et à la même saison.

## Interprétation et limites

La moyenne combinée détermine le verdict, mais reste une **fréquence historique**, pas une probabilité prédictive. Les seuils de 75 % et 50 % sont des filtres de sélection et non une performance démontrée. Le moteur ne calcule ni probabilité calibrée, ni cote juste, ni value. Aucun modèle de Poisson n'est utilisé.

## Données et exécution

- Historique : `data/processed/matches/*.json`.
- Fixtures : `data/processed/goal-predictions.json` (identité, compétition, saison, coup d'envoi, équipes).
- Configuration : `config/btts-v1.json`.
- Sortie : `data/processed/btts-v1-predictions.json`.
- Commande : `python -m pronofoot.btts_v1`.

Le chargement de l'historique réutilise le lecteur commun. La sortie expose les effectifs, occurrences de buts marqués par l'équipe évaluée, fréquences domicile/extérieur, moyenne informative, règle appliquée et indicateurs de qualité.

Aucune cote n'est requise ni calculée. Les critères météo, repos, absences et compositions ne sont pas injectés dans cette version.


## Verdict OUI / NEUTRE / NON

La moyenne arithmétique des deux fréquences détermine le verdict : OUI si elle atteint au moins 75 %, NON si elle est strictement inférieure à 50 %, sinon NEUTRE. Un historique insuffisant reste indisponible.
