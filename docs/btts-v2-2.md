# BTTS V2.2 — Base BTTS V2 et dynamique des équipes uniquement

## Formule
P(BTTS V2.2) = clamp(P(BTTS V2) + ajustement dynamique des équipes, 0, 100).

La probabilité de départ, les lambdas et la méthode Poisson proviennent directement de BTTS V2. Ils ne sont pas recalculés.

## Seuil BTTS conservé
- Seuil OUI : **70 % inclusif**.
- Verdict : OUI si P ≥ 70 %, NON si P ≤ 30 %, NEUTRE entre les deux ; les deux seuils sont inclusifs.
- Ce seuil est celui de BTTS V2 ; il ne reprend pas le seuil O15 de 65 %.
- Les seuils de BTTS V1 et V1.1 restent inchangés.

## Dynamique des équipes
Réutilise exclusivement `data/processed/team-diagnostics.json`, sans recalculer les diagnostics partagés. Quatre signaux : attaque et défense du domicile, attaque et défense de l'extérieur. Barème identique à O15 V2.2 : favorable +2 points, neutre 0, défavorable −2 points par signal ; maximum théorique +8/−8 points. Un diagnostic absent ou dont le statut n'est pas `ok` applique 0 point et reste marqué indisponible/insuffisant, jamais neutre mesuré.

Les diagnostics partagés comparent les cinq derniers matchs aux cinq précédents dans la même saison et compétition, avec les règles du module `team_diagnostics.py`.

## Limites
Modèle exploratoire non calibré. L'ajustement est additif en points de pourcentage et ne constitue pas une preuve d'amélioration prédictive. Les données manquantes ne sont pas inventées.


## Règle NON commune à tous les moteurs V2.x

Le verdict **OUI** conserve le seuil propre au marché et à la variante. Si le OUI n'est pas validé, le verdict est **NON uniquement lorsque la probabilité NON est strictement supérieure à 70 %**, calculée par `100 % − probabilité OUI`. À 70 % exactement ou en dessous, le verdict est **NEUTRE**. Les fréquences historiques ne déclenchent plus le NON dans les moteurs V2.x.
