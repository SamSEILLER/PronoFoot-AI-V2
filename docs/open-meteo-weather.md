# Collecte météo Open-Meteo

## Principe

PronoFoot-AI récupère une prévision horaire pour le lieu du match, au créneau du coup d'envoi. La collecte météo est exécutée après le workflow Odds afin de respecter l'ordre demandé : PitchAPI, Odds, puis météo.

## Horizons et conservation

- J-7 : relevé actualisable ; une nouvelle prévision J-7 remplace la précédente.
- J-2 : relevé initial conservé ; une nouvelle exécution ne le remplace pas.
- Les horizons sont déclenchés sur le jour calendaire UTC du coup d'envoi (écart de 7 ou 2 jours), et non sur une fenêtre de 24 heures glissante.

## Localisation des stades

Le référentiel `data/reference/stadiums.json` est enrichi à la demande, à partir des équipes à domicile des matchs qui atteignent J-7 ou J-2. Wikidata est interrogé sur le libellé exact du club, sa propriété de stade habituel P115 et les coordonnées géographiques P625. Les résultats ambigus ou incomplets restent `unverified`. Aucun repli vers le centre d'une ville ou une localisation approximative n'est effectué.

Cette résolution identifie le stade habituel du club recevant. Elle ne prouve pas qu'un match donné n'a pas été déplacé ou programmé sur terrain neutre ; ces cas doivent être contrôlés avant d'interpréter la météo.

## Données conservées

Chaque fichier `data/processed/weather/{match_id}.json` conserve les identifiants du match, les relevés séparés `stages.J-7` et `stages.J-2`, la date de récupération, l'heure locale et UTC ciblée, la localisation et la source du stade, ainsi que les variables météo horaires.

Le rapport de la dernière exécution est `data/processed/weather/collection-report.json`.

## Limites

Les prévisions à J-7 sont plus incertaines que celles à J-2. Une donnée absente n'est jamais remplacée par une estimation. Open-Meteo peut retourner un créneau manquant ou une erreur ; ces cas apparaissent dans le rapport. Open-Meteo est utilisé sans clé pour l'usage non commercial, avec attribution CC BY 4.0.
