# Collecte météo Open-Meteo

## Principe

PronoFoot-AI récupère une prévision horaire pour le lieu du match, au créneau du coup d'envoi. La collecte météo est exécutée après le workflow Odds.

## Cycle de vie d'une donnée météo

- Le collecteur traite uniquement les matchs dont le coup d'envoi se situe dans les 7 prochains jours.
- À J-7 : création du fichier météo temporaire avec la première prévision disponible.
- À J-2 : récupération d'une nouvelle prévision qui remplace entièrement celle de J-7. Un seul relevé courant existe par match.
- Une relance J-7 ne peut pas faire régresser un relevé déjà actualisé à J-2.
- Lorsque PitchAPI confirme le match dans le flux `played`, la dernière prévision est intégrée à l'objet du match dans `data/processed/matches/{competition}.json`, sous la propriété `weather.forecast`. Le fichier temporaire correspondant est ensuite supprimé.
- Les matchs reportés ou non confirmés comme joués ne sont pas archivés/supprimés sur la seule base de leur date initiale.
- Le transfert historique est idempotent : une météo déjà archivée n'est pas écrasée lors d'une relance.

Le fichier temporaire est `data/processed/weather/{match_id}.json`. Il contient un seul relevé, son horizon de collecte (J-7 ou J-2), la date de récupération, l'heure locale et UTC ciblée, la localisation et la source du stade, ainsi que les variables météo horaires.

Après transfert, l'historique conserve la dernière prévision connue avant le coup d'envoi. Il ne s'agit pas de la météo réellement observée pendant le match.

## Localisation des stades

Le référentiel `data/reference/stadiums.json` est enrichi à la demande, à partir des équipes à domicile des matchs qui atteignent J-7 ou J-2. Wikidata est interrogé sur le libellé exact du club, sa propriété de stade habituel P115 et les coordonnées géographiques P625. Les résultats ambigus ou incomplets restent `unverified`. Aucun repli vers le centre d'une ville ou une localisation approximative n'est effectué.

Cette résolution identifie le stade habituel du club recevant. Elle ne prouve pas qu'un match donné n'a pas été déplacé ou programmé sur terrain neutre ; ces cas doivent être contrôlés avant d'interpréter la météo.

## Rapport et limites

Le rapport de la dernière exécution est `data/processed/weather/collection-report.json`. Les prévisions à J-7 sont plus incertaines que celles à J-2. Une donnée absente n'est jamais remplacée par une estimation. Open-Meteo est utilisé sans clé pour l'usage non commercial, avec attribution CC BY 4.0.
