# λ corrigés selon la force des adversaires

> Statut : moteur expérimental indépendant, non calibré. Cette correction est informative et ne modifie pas les moteurs O15, O25 ou BTTS.

## Objectif et séparation

Le calcul reprend les moyennes offensives et défensives des équipes en tenant compte du niveau de leurs adversaires historiques. Chaque match de l'échantillon est corrigé individuellement selon l'écart de points par match (PPM) entre l'adversaire et l'équipe étudiée.

Le moteur Python V2 produit les moyennes corrigées. L'interface calcule ensuite les λ corrigés en réutilisant les moyennes de buts de la compétition issues du calcul λ de base. Les résultats restent indépendants des moteurs de marchés.

## Périmètre des données

- Même compétition et même saison que le match analysé.
- Matchs terminés avec scores valides, strictement antérieurs au coup d'envoi analysé.
- Recevant : jusqu'aux 5 derniers matchs à domicile.
- Visiteur : jusqu'aux 5 derniers matchs à l'extérieur.
- Pour chaque match historique, les PPM de l'équipe étudiée et de son adversaire sont calculés avec tous leurs matchs éligibles de la saison terminés strictement avant le coup d'envoi de ce match historique. Le calcul du PPM n'est donc pas limité aux seuls cinq matchs retenus.
- Les rencontres ayant exactement le même horaire sont évaluées avant la mise à jour du classement, afin qu'elles ne s'influencent pas mutuellement.

### Minimums et cibles

| Référence | Minimum requis | Cible |
|---|---:|---:|
| Échantillon du recevant à domicile | 1 match | 5 matchs |
| Échantillon du visiteur à l'extérieur | 1 match | 5 matchs |
| Référence de compétition du λ de base | 1 match | 80 matchs |

Les échantillons disponibles sont utilisés même s'ils restent inférieurs aux cibles. Les saisons précédentes ne sont pas ajoutées pour compléter l'historique.

## Barème de correction

L'écart est défini par :

`Δ PPM = PPM(adversaire) − PPM(équipe étudiée)`

| Niveau de l'adversaire | Condition sur Δ PPM | Coefficient buts marqués | Coefficient buts encaissés |
|---|---:|---:|---:|
| Très faible | Δ ≤ −0,50 | × 0,80 | × 1,20 |
| Faible | −0,50 < Δ ≤ −0,20 | × 0,90 | × 1,10 |
| Moyenne | −0,20 < Δ < +0,20 | × 1,00 | × 1,00 |
| Forte | +0,20 ≤ Δ < +0,50 | × 1,10 | × 0,90 |
| Très forte | Δ ≥ +0,50 | × 1,20 | × 0,80 |

Une opposition à un adversaire plus fort augmente le poids des buts marqués et réduit celui des buts encaissés. Une opposition à un adversaire plus faible applique l'effet inverse. La zone moyenne conserve les buts sans correction.

### Historique PPM absent ou limité

- Si l'équipe étudiée ou son adversaire ne possède aucun match antérieur à la date du match historique, les deux coefficients de ce match sont neutres (1,00).
- Le seuil d'avertissement est fixé à moins de 3 matchs antérieurs. L'avertissement signale un PPM peu fiable ; il ne neutralise pas à lui seul les coefficients. Avec 1 ou 2 matchs antérieurs de part et d'autre, le barème est appliqué.
- Les avertissements affichés pour les équipes du match analysé portent sur leur nombre de matchs joués avant le coup d'envoi du match analysé.

## Formules des moyennes corrigées

Pour chaque match historique retenu, les buts sont multipliés par le coefficient correspondant au niveau de l'adversaire.

`Buts marqués corrigés par match = Σ(buts marqués × coefficient marqué) ÷ nombre de matchs retenus`

`Buts encaissés corrigés par match = Σ(buts encaissés × coefficient encaissé) ÷ nombre de matchs retenus`

Les calculs sont effectués séparément pour le recevant à domicile et le visiteur à l'extérieur.

## Formules des λ corrigés

Les moyennes de référence de la compétition sont celles du calcul λ de base (jusqu'aux 80 derniers matchs éligibles). Elles ne sont pas recalculées par le moteur de correction.

`λ domicile corrigé = (attaque corrigée du recevant × défense corrigée du visiteur) ÷ moyenne de buts à domicile de la compétition`

`λ extérieur corrigé = (attaque corrigée du visiteur × défense corrigée du recevant) ÷ moyenne de buts à l'extérieur de la compétition`

`λ total corrigé = λ domicile corrigé + λ extérieur corrigé`

Ici, « attaque corrigée » désigne la moyenne de buts marqués corrigée ; « défense corrigée » désigne la moyenne de buts encaissés corrigée par match.

## Fiabilité affichée dans l'interface

La fiabilité globale est déterminée par le plus faible des trois échantillons :
1. matchs du recevant à domicile ;
2. matchs du visiteur à l'extérieur ;
3. matchs de référence de la compétition.

L'échantillon le moins fourni fixe donc le niveau global, même si les deux autres sont plus complets. Les cibles sont 5 matchs pour chacune des équipes et 80 matchs pour la compétition.

## Limites et statut

- Modèle expérimental, non calibré et non validé hors échantillon.
- Les coefficients sont des règles fixes ; ils ne constituent pas une estimation empirique calibrée de l'effet de la force adverse.
- Un faible historique peut rendre les PPM et les corrections instables.
- Le calcul est indépendant : il n'alimente pas les moteurs O15, O25 ou BTTS.
- Ne pas interpréter les λ corrigés comme des probabilités ou comme une preuve de value.

## Fichiers de référence

- `src/pronofoot/opponent_strength.py` : calcul PPM pré-match et moyennes de buts corrigées.
- `src/pronofoot/lambda_reference.py` : référence λ de base, minimums et cibles des échantillons.
- `SamSEILLER/PronoFoot-AI-interface/scripts/display/matches.js` : affichage des échantillons, de la fiabilité et calcul des λ corrigés.
