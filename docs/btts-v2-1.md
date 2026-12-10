# BTTS V2.1 — Base BTTS V2 ajustée par le repos et la fatigue

## 1. Rôle du moteur

BTTS V2.1 est une variante de BTTS V2. Elle reprend la probabilité OUI calculée par BTTS V2 et lui applique un ajustement additif en points de pourcentage lié au délai de repos de chacune des deux équipes.

Le moteur BTTS V2 reste inchangé : V2.1 produit une sortie distincte et conserve la probabilité de base afin de rendre l'ajustement traçable.

## 2. Formule

\[
P(\mathrm{BTTS\ V2.1}) =
\operatorname{clamp}\left(
P(\mathrm{BTTS\ V2}) + A_{repos/fatigue},
0, 100
\right)
\]

avec :

\[
A_{repos/fatigue} = A_{domicile} + A_{extérieur}
\]

La probabilité NON est le complément de la probabilité OUI :

\[
P(\mathrm{NON}) = 100 - P(\mathrm{OUI})
\]

Le résultat final est borné entre 0 % et 100 %. Les pénalités des deux équipes s'additionnent ; aucun bonus positif n'est appliqué.

## 3. Seuils et verdicts

Configuration : `config/btts-v2-1.json`.

- Seuil OUI : **70 % inclusif**.
- Seuil NON : **probabilité NON strictement supérieure à 70 %**.
- Si le seuil OUI est atteint : **OUI**.
- Sinon, si la probabilité NON est strictement supérieure à 70 % : **NON**.
- Dans tous les autres cas : **NEUTRE**.
- À 70 % exactement de probabilité NON : **NEUTRE**.

La règle NON utilise exclusivement le complément de la probabilité OUI. Les fréquences historiques éventuellement jointes à la prédiction sont des informations de contexte et ne déclenchent pas le verdict NON. Les données insuffisantes de BTTS V2 restent indisponibles dans V2.1.

## 4. Barème de repos/fatigue

Le repos est calculé entre le coup d'envoi du match cible et le dernier match antérieur connu de chaque équipe dans l'historique disponible.

| Délai de repos | Niveau | Ajustement par équipe |
|---|---|---:|
| ≤ 24 heures | Très élevé | −4 points |
| > 24 h et ≤ 48 h | Élevé | −3 points |
| > 48 h et ≤ 72 h | Modéré | −2 points |
| > 72 h et ≤ 96 h | Faible | −1 point |
| > 96 heures | Très faible | 0 point |

Exemples :
- Deux équipes avec un repos inférieur ou égal à 24 h : ajustement cumulé de −8 points.
- Une équipe avec 24 h de repos et l'autre avec 72 h : ajustement cumulé de −6 points.
- Deux équipes avec plus de 96 h de repos : aucun ajustement.

Les bornes sont inclusives comme indiqué dans le tableau : 24 h appartient à « très élevé », 48 h à « élevé », 72 h à « modéré » et 96 h à « faible ».

## 5. Données de repos et couverture

Source utilisée : `data/processed/recent-form.json`.

- Les noms d'équipes sont normalisés pour faire correspondre les entrées de l'historique.
- Seuls les matchs dont la date est strictement antérieure au coup d'envoi cible sont pris en compte.
- Le dernier match antérieur connu détermine le délai de repos.
- L'historique récent est partiel : il contient au maximum cinq matchs par compétition. Si une équipe a joué dans une compétition absente ou non couverte, son dernier match réel peut manquer et le repos estimé peut être surestimé.
- Si aucune date exploitable n'est disponible, le statut de repos est `unavailable` et l'ajustement appliqué est de 0 point. Aucune fatigue n'est inventée.

La sortie conserve, pour chaque équipe, le statut de disponibilité, le niveau de fatigue, le repos en heures/jours, les points appliqués et l'indicateur de couverture.

## 6. Sorties et traçabilité

Fichier de sortie : `data/processed/btts-v2-1-predictions.json`.

Pour chaque match disponible, la prédiction expose notamment :
- `base_probability_yes` : probabilité OUI héritée de BTTS V2 ;
- `fatigue_adjustment_points` : somme des ajustements domicile et extérieur ;
- `probability_yes` et `probability_no` : probabilités finales ;
- `threshold_pct`, `selection`, `no_threshold_pct` et la règle de sélection ;
- `fatigue.home` et `fatigue.away` : détail du repos de chaque équipe ;
- `base_engine` : `BTTS V2` ;
- `calibration_status` : `not_calibrated`.

Le bloc qualité indique le nombre de matchs total, le nombre de prédictions disponibles et le nombre de prédictions disponibles pour lesquelles au moins une donnée de repos manque.

## 7. Fichiers du moteur

| Élément | Chemin |
|---|---|
| Code | `src/pronofoot/btts_v2_1.py` |
| Configuration | `config/btts-v2-1.json` |
| Tests | `tests/test_btts_v2_1.py` |
| Entrée probabiliste | `data/processed/btts-v2-predictions.json` |
| Historique de repos | `data/processed/recent-form.json` |
| Sortie | `data/processed/btts-v2-1-predictions.json` |
| Workflow de recalcul | `.github/workflows/recalculate-btts.yml` |

Le workflow BTTS exécute les tests ciblés BTTS, recalcule les moteurs BTTS V1 à V2.3, valide les JSON, commit les résultats dans V2 et publie les fichiers correspondants dans le dépôt de l'interface.

## 8. Tests couverts

Le fichier `tests/test_btts_v2_1.py` vérifie notamment :
- les cinq classes de repos et leurs bornes ;
- l'addition des pénalités des deux équipes ;
- la pénalité cumulée maximale ;
- l'absence de pénalité inventée quand les données d'une équipe sont indisponibles ;
- le bornage de la probabilité entre 0 % et 100 % ;
- le caractère strict du seuil NON : 70 % exactement donne NEUTRE, au-dessus de 70 % donne NON si le OUI n'est pas validé.

## 9. Limites d'interprétation

BTTS V2.1 est une règle heuristique appliquée à une probabilité de base non calibrée. La pénalité de repos/fatigue n'est pas une mesure médicale ou une estimation validée de la fatigue réelle. La couverture historique partielle peut manquer des matchs disputés dans d'autres compétitions.

La présence d'une probabilité ou d'un verdict OUI/NON/NEUTRE ne garantit ni le résultat du match ni la rentabilité d'un pari. Les performances de BTTS V2 et BTTS V2.1 doivent être comparées séparément sur les mêmes matchs, avec une couverture et une période identiques.
