# BTTS V2.3 — Base BTTS V2 et critère météo uniquement

## Formule
P(BTTS V2.3) = P(BTTS V2) + Météo. La météo est un diagnostic contextuel affiché séparément ; aucun ajustement numérique n'est appliqué à la probabilité à ce stade.

## Seuil BTTS conservé
- Seuil OUI : **70 % inclusif**, identique à BTTS V2 ; seuil NON : **P(NON) strictement supérieure à 70 %**.
- Verdict : OUI si P ≥ 70 % ; sinon NON si P(NON) > 70 % ; sinon NEUTRE.
- Les seuils propres à BTTS V1 et V1.1 restent inchangés.

## Critère météo
Prévisions horaires Open-Meteo dans `data/processed/weather/{match_id}.json`, avec un créneau situé à 90 minutes maximum du coup d'envoi. Variables : température à 2 m, probabilité et quantité de précipitations, neige, vent à 10 m, rafales et code WMO.

Signaux exploratoires : température ≥30 °C ou ≤0 °C, précipitations ≥2 mm, probabilité ≥80 %, neige >0, vent ≥40 km/h, rafales ≥60 km/h, codes WMO de neige/orage. Ces seuils sont des repères descriptifs, pas des seuils prédictifs validés.

Météo absente, créneau trop éloigné ou variables incomplètes : statut non évalué/partiel ; aucune donnée n'est inventée.

## Règle de décision
`weather_adjustment_points = 0`. La probabilité BTTS V2 est conservée à l'identique ; la météo sert de diagnostic qualitatif. Aucun poids arbitraire avant validation historique.

## Limites
Probabilités non calibrées. Les prévisions archivées sont les prévisions disponibles avant le match, pas la météo observée.


## Règle NON commune à tous les moteurs V2.x

Le verdict **OUI** conserve le seuil propre au marché et à la variante. Si le OUI n'est pas validé, le verdict est **NON uniquement lorsque la probabilité NON est strictement supérieure à 70 %**, calculée par `100 % − probabilité OUI`. À 70 % exactement ou en dessous, le verdict est **NEUTRE**. Les fréquences historiques ne déclenchent plus le NON dans les moteurs V2.x.
