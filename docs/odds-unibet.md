# Collecte des cotes Unibet — Odds-API.io

## Objectif

Collecter tous les marchés et toutes les lignes que Odds-API.io renvoie pour le bookmaker **Unibet**, uniquement pour les matchs PitchAPI dont le coup d'envoi est compris entre l'instant de collecte et les 48 heures suivantes.

Le collecteur réutilise les fichiers locaux data/processed/matches_future/. Il ne fait aucun nouvel appel PitchAPI.

## Fonctionnement et rapprochement

1. Charger les matchs futurs déjà enregistrés par V2.
2. Filtrer strictement les coups d'envoi sur la fenêtre [maintenant, maintenant + 48 h].
3. Interroger une seule fois GET /v3/events avec sport=football, status=pending, bookmaker=Unibet, from, to et limit=5000.
4. Associer les événements Odds API aux matchs V2 par compétition, équipes dans le même ordre et coup d'envoi à 10 minutes maximum. Les compétitions sont rapprochées par les noms/slugs connus ; aucune correspondance par simple sous-chaîne n'est acceptée.
5. Rejeter les correspondances absentes ou ambiguës.
6. Regrouper les événements associés par lots de dix dans GET /v3/odds/multi, avec bookmakers=Unibet.
7. Ne pas transmettre de paramètre markets : la réponse conserve tous les marchés et toutes les lignes retournés par le fournisseur.

Le nom du bookmaker est sensible à la casse et est fixé à Unibet. Les autres bookmakers ne sont pas utilisés.

## Limitation des requêtes

Le workflow fixe ODDS_MAX_REQUESTS_PER_RUN=20. Ce budget comprend la requête de découverte /events et les appels groupés /odds/multi. Avec un lot de dix événements, cela permet au maximum 19 lots de prix, soit jusqu'à 190 événements associés par exécution.

Ce plafond est une limite interne prudente par exécution ; il ne prétend pas représenter le quota horaire exact du compte Odds-API.io. Il peut être modifié via la variable ODDS_MAX_REQUESTS_PER_RUN, sans dépasser le quota contractuel du compte. En cas de HTTP 429, le collecteur arrête immédiatement les appels restants, enregistre le statut et ne fait pas de boucle de retry.

Si le budget est atteint, les événements restants sont explicitement marqués skipped_request_budget. Ils ne sont pas considérés comme ayant des cotes.

## Données conservées

- data/raw/odds-api/YYYY-MM-DD/ : réponses JSON brutes de /events et de chaque lot /odds/multi, avec paramètres non secrets et en-têtes de quota utiles.
- data/processed/odds/unibet/YYYY-MM-DD/snapshot-HHMMSSZ.json : snapshot des matchs rapprochés, avec toutes les données de marchés Unibet renvoyées.
- data/processed/odds/unibet/YYYY-MM-DD/collection-report-HHMMSSZ.json : résumé de la collecte.

Les tableaux de marchés sont conservés tels que reçus : nom du marché, updatedAt, lignes, sélections, prix et champs supplémentaires. Le collecteur compte les marchés et lignes, mais ne réduit pas la réponse à une liste prédéfinie de marchés. Les réponses brutes restent la référence en cas d'évolution du schéma.

Une absence de bookmaker, de marché ou de ligne reste une absence ; aucune cote n'est inventée ni complétée avec un ancien snapshot.

## Statuts

- COMPLETE : toutes les rencontres locales dans la fenêtre ont été rapprochées et les réponses Unibet sont présentes.
- PARTIAL : couverture incomplète, match non rapproché/ambigu, erreur fournisseur, marché absent ou budget atteint.
- PARTIAL_RATE_LIMITED : Odds-API.io a répondu HTTP 429 ; les appels suivants sont arrêtés.
- NO_FIXTURES : aucun match PitchAPI éligible n'est prévu dans les prochaines 48 heures. Le collecteur n'appelle pas Odds-API.io, écrit son rapport et termine normalement (succès technique, sans cote disponible).

Le statut de collecte ne constitue pas une recommandation de pari ni une validation de value.

## Workflow

Fichier : .github/workflows/odds-unibet-collection.yml

- Déclenchement automatique après le succès de **Synchronisation des matchs PitchAPI** planifiée (pas après une collecte PitchAPI lancée manuellement).
- Déclenchement manuel disponible dans GitHub Actions.
- Les snapshots bruts et traités sont commités sur main.
- Un artifact de diagnostic est conservé 30 jours.

Secret requis dans le dépôt V2 : ODDS_API_KEY. Ne jamais placer la clé dans les fichiers, les paramètres sauvegardés, les rapports ou les logs.

## Lancement manuel

1. Ouvrir l'onglet Actions du dépôt V2.
2. Choisir **Collecte des cotes - matchs prochaines 48H**.
3. Cliquer sur Run workflow, choisir main, puis confirmer.
4. Vérifier le statut, le nombre de fichiers futurs détectés, les matchs dans la fenêtre, les marchés/lignes et les requêtes consommées dans le rapport.

Si le statut est NO_FIXTURES, consulter les champs project_root, future_data_directory et future_files du rapport ainsi que l'étape de diagnostic du checkout. Vérifier les dates de coup d'envoi : il est normal qu'aucun match ne tombe dans la fenêtre de 48 heures.

## Limites

- La collecte dépend de la couverture réelle d'Unibet dans Odds-API.io pour chaque événement.
- Le rapprochement est volontairement strict ; les noms d'équipes ou de ligues inconnus sont laissés non rapprochés plutôt que devinés.
- L'API peut ne pas renvoyer certains marchés pour un match donné.
- GitHub Actions peut retarder les workflows déclenchés par un autre workflow.
- Les tests unitaires vérifient le filtrage temporel, le rapprochement, le regroupement et la conservation des marchés ; seule une exécution réelle dans Actions valide la réponse du compte et sa couverture effective.
