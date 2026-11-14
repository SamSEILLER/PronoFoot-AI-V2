# Enrichissement GPS des stades

Le référentiel `data/reference/stadiums.json` est enrichi par lots avec OpenStreetMap Nominatim, sans Wikidata.

## Lancer un lot

Dans GitHub : **Actions → Enrichissement GPS des stades (OpenStreetMap) → Run workflow**.

- `offset` : index de départ (0, 30, 60, …).
- `limit` : nombre de clubs du lot (30 conseillé, 50 maximum).

Répéter avec les offsets suivants jusqu'à couvrir les 290 clubs. Les coordonnées déjà présentes ne sont jamais écrasées.

## Règles de validation

1. Priorité au résultat OSM de catégorie `leisure`, type `stadium`.
2. Si aucun stade n'est identifié, recherche d'une localité (city/town/village/municipality) pour renseigner uniquement `city_coordinates`.
3. Si aucune correspondance conforme n'est trouvée, les coordonnées restent nulles.
4. Chaque résultat conserve le fournisseur, l'URL de l'objet OSM et la date de récupération.
5. Le script respecte la limite d'une requête par seconde de Nominatim. Les lots sont limités à 50 clubs pour rester courts.

Les coordonnées issues d'OSM sont des coordonnées de l'objet géographique correspondant, pas une garantie que le match se joue effectivement dans ce stade (terrain neutre ou délocalisation à vérifier).
