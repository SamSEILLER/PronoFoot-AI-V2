# BTTS V2.3 — Base BTTS V2 et critère météo uniquement

## Formule
P(BTTS V2.3) = P(BTTS V2) + Météo. La météo est un diagnostic contextuel affiché séparément ; aucun ajustement numérique n'est appliqué à la probabilité à ce stade.

## Seuil BTTS conservé
- Seuil OUI : **70 % inclusif**, identique à BTTS V2 ; seuil NON complémentaire : **30 % inclusif**.
- Verdict : OUI si P ≥ 70 %, NON si P ≤ 30 %, NEUTRE entre les deux.
- Les seuils propres à BTTS V1 et V1.1 restent inchangés.

## Critère météo
Prévisions horaires Open-Meteo dans `data/processed/weather/{match_id}.json`, avec un créneau situé à 90 minutes maximum du coup d'envoi. Variables : température à 2 m, probabilité et quantité de précipitations, neige, vent à 10 m, rafales et code WMO.

Signaux exploratoires : température ≥30 °C ou ≤0 °C, précipitations ≥2 mm, probabilité ≥80 %, neige >0, vent ≥40 km/h, rafales ≥60 km/h, codes WMO de neige/orage. Ces seuils sont des repères descriptifs, pas des seuils prédictifs validés.

Météo absente, créneau trop éloigné ou variables incomplètes : statut non évalué/partiel ; aucune donnée n'est inventée.

## Règle de décision
`weather_adjustment_points = 0`. La probabilité BTTS V2 est conservée à l'identique ; la météo sert de diagnostic qualitatif. Aucun poids arbitraire avant validation historique.

## Limites
Probabilités non calibrées. Les prévisions archivées sont les prévisions disponibles avant le match, pas la météo observée.
