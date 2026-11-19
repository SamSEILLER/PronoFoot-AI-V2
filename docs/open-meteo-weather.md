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

Le référentiel statique `data/reference/stadiums.json` contient les 290 clubs identifiés dans les historiques PitchAPI. Le champ canonique `home_stadium` décrit le stade habituel du club, distinct du lieu éventuellement utilisé pour un match donné. Les noms de stade sont confirmés à partir de plusieurs matchs récents à domicile. À la dernière mise à jour du référentiel, 237 clubs disposent de coordonnées de stade, 52 de coordonnées de ville et 1 club reste sans coordonnées exploitables. Shakhtar Donetsk conserve Donbas Arena comme stade historique, mais aucune coordonnée n’est utilisée par défaut car le club dispute ses matchs dans des enceintes variables selon la compétition.

Dans chaque entrée club, `home_stadium` contient `name`, `city`, `coordinates`, `city_coordinates`, `status` et `source`. Les anciens champs plats sont conservés temporairement pour compatibilité, mais `home_stadium` devient la référence canonique. Les coordonnées de ville ne sont utilisées qu’en repli documenté.

Le collecteur météo n’effectue aucun géocodage à l’exécution. Il suit cet ordre :
1. `match_venue.coordinates` si le match possède un lieu spécifique explicitement vérifié.
2. `home_stadium.coordinates` du club recevant.
3. `home_stadium.city_coordinates` comme repli approximatif vérifié.
4. Pas de prévision si aucune position vérifiée n’est disponible.

Le champ optionnel `match_venue` appartient au match, pas à la fiche du club. Il ne doit être renseigné qu’avec une source fiable confirmant le lieu exact de cette rencontre. Les matchs PitchAPI actuellement normalisés ne fournissent pas de champ de stade : en l’absence de donnée spécifique, le collecteur utilise donc le stade habituel du club.

Chaque entrée renseigne `location_status` et `location_source` pour tracer la provenance des coordonnées. Les coordonnées de stade proviennent du référentiel statique WorldSoccerStadiums ; les associations club/stade/ville sont recoupées avec le jeu palomaval/football. Pour les clubs sans coordonnées de stade, les coordonnées de ville ont été ajoutées uniquement lorsqu'une association unique club-ville-pays et une correspondance ville-pays dans le jeu de coordonnées étaient disponibles. Les sources et méthodes sont conservées dans `location_source`. Les rapports sont `data/processed/stadium_coordinates_import_report.json` et `data/processed/city_coordinates_import_report.json`.

Aucune dépendance à Wikidata n'est utilisée. Les noms de stade fournis par PitchAPI ne sont pas transformés en coordonnées sans une source géographique identifiable. Une localisation de ville reste une approximation et ne doit pas être présentée comme la météo exacte au niveau de la pelouse.

Le référentiel identifie le stade habituel du club recevant. Il ne garantit pas qu'un match donné n'a pas été déplacé ou programmé sur terrain neutre ; ces situations doivent être vérifiées avant d'interpréter la météo.

## Rapport et limites

Le rapport de la dernière exécution est `data/processed/weather/collection-report.json`. Les prévisions à J-7 sont plus incertaines que celles à J-2. Une donnée absente n'est jamais remplacée par une estimation. Open-Meteo est utilisé sans clé pour l'usage non commercial, avec attribution CC BY 4.0.


## Lieux spécifiques à une rencontre

Les lieux temporaires, neutres ou déplacés sont gérés dans `data/reference/match_venues.json`, séparément du stade habituel du club. Le fichier est indexé par identifiant de match PitchAPI (`provider_match_id`). Une entrée ne remplace le stade habituel que si `status` vaut `verified` et si les coordonnées latitude/longitude sont valides. Sans entrée vérifiée, le collecteur conserve le repli vers le stade habituel. Les lieux historiques ou inactifs ne doivent jamais être enregistrés comme lieux spécifiques actuels.

Schéma d'une entrée : `matches[provider_match_id] = {name, city, coordinates: {latitude, longitude}, status: "verified", source}`. Le champ `source` doit documenter une annonce officielle du club, de la compétition ou de l'organisateur confirmant le lieu pour cette rencontre. Les coordonnées seules ne prouvent pas que le match y est joué.


## Résilience des requêtes

La fenêtre de prévision est adaptée à la date du match au lieu de demander systématiquement 16 jours : le collecteur calcule l'écart entre la date UTC actuelle et celle du coup d'envoi, puis ajoute deux jours de marge pour couvrir le décalage possible entre UTC et la date locale du stade (Open-Meteo commence ses séries horaires à 00:00 dans le fuseau demandé). La valeur est bornée entre 1 et 16 jours. Les 13 variables horaires et la vérification du créneau UTC exact restent inchangées ; si l'heure du match n'est pas présente, la prévision est rejetée et aucune valeur n'est inventée.

Chaque appel Open-Meteo utilise un timeout de 30 secondes et jusqu'à trois nouvelles tentatives après la tentative initiale (quatre tentatives maximum). Les timeouts, erreurs de connexion et réponses HTTP 429/500/502/503/504 sont réessayés avec un délai progressif de 2, 4 puis 8 secondes ; un en-tête `Retry-After` valide est respecté (plafond de 20 secondes). Les erreurs HTTP non transitoires ne sont pas réessayées.

Le rapport compte les requêtes et les reprises, y compris les tentatives échouées. Si au moins une collecte échoue, le statut reste `PARTIAL` et le processus termine en erreur pour que GitHub Actions ne présente pas une collecte incomplète comme réussie. Les fichiers de prévision déjà enregistrés ne sont remplacés qu'après réception et validation d'une nouvelle réponse complète.

## Publication dans l'interface

Le workflow de publication agrège les fichiers individuels en `data/processed/weather.json`, indexé par identifiant de match, puis le publie dans `SamSEILLER/PronoFoot-AI-interface/data/weather.json`. Le détail de chaque rencontre affiche ces données dans un accordéon « Météo » : conditions, température, ressenti, pluie, vent, humidité, nébulosité, lieu utilisé et date de collecte. Si aucun fichier de prévision n'existe pour le match, l'interface indique explicitement que la donnée est indisponible.
