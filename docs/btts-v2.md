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
- Verdict : OUI si P ≥ 70 % ; sinon NON si P(NON) > 70 % ; sinon NEUTRE.
- Modèle indépendant de BTTS V1, O15 V2 et O25 V2 ; statut de calibration : `not_calibrated`.

BTTS V1 reste un indicateur historique « équipe marque au moins un but » ; BTTS V2 est le marché classique où les deux équipes doivent marquer. Aucune cote juste ni value n'est produite sans cote réelle vérifiée.


## Règle NON commune à tous les moteurs V2.x

Le verdict **OUI** conserve le seuil propre au marché et à la variante. Si le OUI n'est pas validé, le verdict est **NON uniquement lorsque la probabilité NON est strictement supérieure à 70 %**, calculée par `100 % − probabilité OUI`. À 70 % exactement ou en dessous, le verdict est **NEUTRE**. Les fréquences historiques ne déclenchent plus le NON dans les moteurs V2.x.

## Ajustement repos / fatigue (intégré à V2)

Après le calcul Poisson initial et avant la règle de sélection, le moteur applique un ajustement proportionnel à la probabilité OUI à partir du dernier match terminé connu de chaque équipe, toutes compétitions chargées confondues, strictement antérieur au coup d'envoi cible. Faute d'heure de fin réelle, le repos est mesuré comme l'intervalle entre les deux coups d'envoi (proxy), et non comme le temps exact depuis le coup de sifflet final. Le calcul utilise les identifiants d'équipe lorsqu'ils sont disponibles, sinon le nom exact normalisé.

| Repos depuis le dernier match | Ajustement par équipe |
|---|---:|
| Moins de 24 h | −8 % |
| De 24 h à moins de 48 h | −5 % |
| De 48 h à moins de 72 h | −2 % |
| De 72 h à moins de 96 h | 0 % |
| De 96 h à moins de 120 h | +1 % |
| De 120 h à 144 h inclus | +2 % |
| Plus de 144 h | +3 % |

Les deux ajustements sont additionnés, puis le cumul est plafonné entre **−12 % et +5 %**. La formule est P_ajustée = P_initiale × (1 + ajustement_cumulé / 100). La probabilité NON est recalculée par complément à 100 %, puis la sélection est recalculée avec le seuil propre au marché.

La sortie JSON conserve `probability_yes_before_rest_adjustment` et expose `rest_adjustment`, avec le repos estimé, l'ajustement de chaque équipe, le cumul brut et le cumul appliqué. Si l'historique de repos d'une équipe manque, aucun repos n'est inventé : son ajustement vaut 0 et le statut global est `partial`. Si l'heure du match cible est invalide, l'ajustement n'est pas appliqué.

Ce barème est une hypothèse de modélisation intégrée, **non encore validée statistiquement**. Les probabilités des trois moteurs restent `not_calibrated` ; un backtest chronologique comparatif devra mesurer l'apport réel de cet ajustement.
