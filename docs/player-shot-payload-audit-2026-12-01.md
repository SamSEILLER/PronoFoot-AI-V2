# Audit complémentaire — payloads tirs, identifiants joueurs et statistiques individuelles
Date: 2026-12-01
Dépôt: SamSEILLER/PronoFoot-AI-V2 + PronoFoot-AI-interface

## Verdict
L'audit du code confirme que le pipeline collecte des payloads bruts PitchAPI `/v1/matches/{match_id}/shots` pour jusqu'à 10 matchs récents par équipe (même compétition et saison) des prochaines affiches. L'interface « Accordéon Tirs » sait lire les événements de buts et afficher le nom du buteur ainsi que la minute. Mais l'audit n'a pas pu inspecter les données brutes actuelles du fichier volumineux `data/processed/match-analytics.json` via l'accès GitHub disponible. Donc les taux réels de couverture, présence des player IDs, tirs individuels et détails des événements restent NON CONFIRMÉS.

## 1. Endpoint et collecte
Client PitchAPI:
- `GET /v1/matches/{match_id}/stats`
- `GET /v1/matches/{match_id}/shots`
- Les deux réponses sont stockées sous `team_stats` et `shots` dans `match-analytics.json`, si `data` est un objet.
- Les erreurs endpoint sont isolées match par match et enregistrées via `stats_status` / `shots_status`.
- Portée de collecte: jusqu'à 10 derniers matchs par équipe à venir, saison et compétition identiques; les IDs de matchs uniques sont dédupliqués.

## 2. Accordéon Tirs — capacités confirmées par le code interface
Le renderer `scripts/display/matches.js`:
- Lit `item.shots.periods`, puis chaque `period.shots`.
- Utilise `shot.team_id` pour séparer les tirs par équipe.
- Lit `shot.expected_goals` pour calcul xG à certains endroits.
- Pour les événements de buts, utilise `shot.player.name` et la minute (`minute`, `minute_added`) quand présents.
- Affiche les buteurs de l'équipe dans les matchs sélectionnés; la section est limitée à un maximum de 5 matchs récents.
- Les tentatives de tirs individuelles ne sont actuellement pas affichées dans l'accordéon.
- Les métriques tirs totaux/cadrés/dans-hors surface visibles ailleurs sont des métriques d'équipe.

## 3. Identifiants joueurs
CONFIRMÉ: l'interface affiche les buteurs via `shot.player.name`.
NON CONFIRMÉ: `shot.player.id` ou un identifiant fournisseur stable. Le code affiché ne démontre pas qu'il existe.
Risque: rapprochement par nom seul (homonymes, translittération, accents, noms incomplets). Pas de jointure automatique avec disponibilité/compositions tant que la clé fiable n'est pas auditée.

## 4. Données de buts individuelles
Signal potentiellement exploitable:
- événements de but et buteur, si disponibles dans le payload;
- minute du but;
- nombre de matchs où le payload shots est disponible.
Ce signal peut mesurer une contribution offensive récente seulement. Il ne prouve pas le rôle clé global et ne remplace pas minutes/titularisations, participation, assists, tirs individuels ou contribution défensive.

## 5. Données individuelles non confirmées
| Champ | Statut | Commentaire |
|---|---|---|
| Buteur (nom) | Confirmé côté renderer | `shot.player.name` |
| Minute / minute ajoutée | Confirmé côté renderer | affichage événements but |
| Player ID stable | Non confirmé | aucune jointure démontrée |
| Toutes tentatives par joueur | Non confirmé | payload peut contenir tirs; UI ne les expose pas |
| Tirs cadrés joueur | Non confirmé | métriques affichées sont équipe |
| Minutes saison | Non trouvé/confirmé | aucune source individuelle auditée |
| Titularisations saison | Non trouvé/confirmé | lineups sont match-level et snapshots ponctuels |
| Apparitions saison | Non trouvé/confirmé | pas d'agrégat individuel |
| Passes décisives | Non confirmé | renderer buts ne montre que buteur |
| Position stable | Non confirmé | lineup peut donner position ponctuelle; payload actuel non inspecté |

## 6. Pourquoi le JSON de données n'a pas été vérifié directement
GitHub connector a renvoyé le contenu vide pour le fichier volumineux `match-analytics.json`; l'accès raw a refusé la lecture en raison de la taille. Il serait incorrect de donner des pourcentages de couverture ou d'affirmer la présence des IDs sans examiner le fichier réel.

## 7. Conclusion de faisabilité
- Contribution offensive récente par événements de buts: FAISABLE sous réserve couverture shots et identification fiable.
- Score importance complet: NON FAISABLE à ce stade avec les sources confirmées.
- Impact absence: calcul provisoire seulement lorsque l'importance est fiable; sinon « non évalué ».
- Aucune correction du moteur de prédiction ne doit être appliquée maintenant.

## 8. Audit de données à exécuter pour fermer les inconnues
Ajouter une étape de diagnostic sur les payloads réellement présents dans `match-analytics.json` (sans exporter les données sensibles ou volumineuses), avec compteurs:
1. Nombre de matchs, `shots_status=available`, invalid/unavailable et taux de couverture.
2. Nombre d'événements shots total; nombre d'événements goal vs non-goal selon schema réellement observé.
3. Pour chaque event: présence player.name, player.id, team_id, minute, expected_goals et autres champs; fréquence et types.
4. Déduplication et player IDs uniques; ambiguïtés de nom.
5. Buteurs uniques et événements de buts par équipe/compétition/fenêtre.
6. Test de cohérence: événements buts versus score du match (sans supposer que tous événements sont capturés).
7. Export d'un rapport compact JSON et markdown, sans raw payload.

Puis, si la couverture est suffisante, créer une agrégation joueur saison/récente. Il faut également identifier une source fiable pour apparitions/minutes/titularisations avant de calculer le score global d'importance.
