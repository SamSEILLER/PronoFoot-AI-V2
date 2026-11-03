# Architecture des pronostics

Cette couche calcule les probabilités par marché à partir des données normalisées du moteur. Elle ne déclenche aucune collecte PitchAPI/Odds-API.

## Principes
- Un module indépendant par marché.
- Les modèles statistiques communs sont séparés des marchés.
- Les probabilités ne sont pas des cotes et ne constituent pas une value sans cote réelle vérifiée.
- Les entrées/sorties seront typées et documentées après audit des JSON disponibles.
- Gemini est réservé à l'enrichissement contextuel (blessures, suspensions, retours, fatigue, confrontations et synthèse). Il ne remplace pas les calculs probabilistes.

## Arborescence
- `markets/` : calculs par type de pari.
- `models/` : modèles statistiques.
- `gemini/` : future intégration Gemini, sans clé ni appel API dans ce scaffold.
- `common/` : fonctions partagées pour probabilités et cotes.
