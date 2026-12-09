# BTTS V2 — moteur Poisson indépendant

- Marché : **BTTS classique — les deux équipes marquent (OUI)**.
- Seuil de sélection : **70 %**.
- Même compétition et même saison ; historique strictement antérieur au coup d'envoi.
- Équipe à domicile : ses matchs à domicile ; équipe à l'extérieur : ses matchs à l'extérieur.
- Minimum : 2 matchs admissibles par équipe ; maximum : 10 plus récents.
- Moyennes de compétition : toutes les observations antérieures admissibles, sans minimum de 5.
- Lissage : `(taux observé × n + moyenne compétition × 5) / (n + 5)`.
- Lambdas : moyenne de buts du lieu × force offensive lissée × faiblesse défensive adverse lissée.
- Probabilité BTTS : `(1 - exp(-lambda_home)) × (1 - exp(-lambda_away))`.
- Verdict : OUI si P ≥ 70 %, NON si P ≤ 30 %, NEUTRE entre les deux ; les deux seuils sont inclusifs.
- Modèle indépendant de BTTS V1, O15 V2 et O25 V2 ; statut de calibration : `not_calibrated`.

BTTS V1 reste un indicateur historique « équipe marque au moins un but » ; BTTS V2 est le marché classique où les deux équipes doivent marquer. Aucune cote juste ni value n'est produite sans cote réelle vérifiée.


## Règle NON commune à tous les moteurs V2.x

Le verdict **OUI** conserve le seuil propre au marché et à la variante. Si le OUI n'est pas validé, le verdict est **NON uniquement lorsque la probabilité NON est strictement supérieure à 70 %**, calculée par `100 % − probabilité OUI`. À 70 % exactement ou en dessous, le verdict est **NEUTRE**. Les fréquences historiques ne déclenchent plus le NON dans les moteurs V2.x.
