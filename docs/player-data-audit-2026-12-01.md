# Audit des sources de données joueur — Importance & absences
Date: 2026-12-01

## Sources examinées
- `src/pronofoot/season_stats.py`: statistiques de buts par équipe/compétition/saison, basées sur les résultats de matchs finis. Cette source ne fournit pas de statistiques individuelles de joueurs.
- `src/pronofoot/match_analytics.py`: sélectionne les 10 derniers matchs de chaque équipe à venir (même compétition et saison), collecte `get_match_stats` et `get_match_shots` pour chaque match sélectionné. Les erreurs analytiques sont isolées et ne bloquent pas le pipeline.
- `data/processed/match-analytics.json`: fichier existant, trop volumineux pour être retourné par le connecteur GitHub en contenu brut; le contenu intégral et ses compteurs de couverture n'ont donc pas pu être vérifiés ici.
- `scripts/display/matches.js` dans le dépôt interface: l'accordéon « Tirs » consomme ces données. Il affiche les métriques de tirs d'équipe et les événements de buts (nom du buteur/minute). Le code précise que les tentatives individuelles ne sont plus affichées.
- `data/season-goals.json` côté interface: fichier existant mais son contenu n'a pas pu être inspecté à cause de sa taille via le connecteur.

## Confirmé par code
### Match analytics
- Portée: les 10 derniers matchs terminés, par équipe, dans la même compétition et saison que les prochains matchs.
- Collecte: stats de match et événements de tirs sont appelés séparément pour chaque match sélectionné.
- Couverture est rapportée avec `stats_status` et `shots_status`; la collecte peut être unavailable, invalid_response ou provider_error.
- L'interface limite la synthèse de buteurs/événements à un maximum de 5 derniers matchs dans la zone Tirs.
- Les buts sont affichés sous forme de liste d'événements avec joueur et minute lorsque l'événement est fourni.
- Les tentatives de tirs individuelles ne sont pas affichées actuellement. Les métriques tirs/cadrés/dans-hors surface sont des statistiques d'équipe, pas un profil joueur.

## Utilisation pour importance joueur
### Signal disponible
- Buts marqués récents (événements de but) par joueur, seulement si les événements existent et sont identifiables.
- Potentiel de calcul: buts sur les 5 derniers matchs d'équipe couverts, nombre de matchs avec événement, récence et couverture.

### Limites
- Ce signal ne suffit pas à définir « joueur clé » à lui seul.
- La fenêtre observée est courte (5 matchs dans l'accordéon; collecte analytique jusqu'à 10 matchs par équipe).
- Absence d'événement de but ne signifie pas zéro but si la couverture du match est indisponible.
- Aucun total de buts joueur saison, minutes, titularisations, apparitions ou tirs individuels n'a été confirmé dans les sources examinées.
- Les noms seuls peuvent ne pas être une clé fiable de rapprochement; il faut un identifiant joueur ou une normalisation avec audit d'ambiguïtés.

## Conclusion
Le signal « buts récents du joueur » est exploitable comme critère complémentaire de contribution offensive, avec un statut de couverture et une confiance. Il ne doit pas être utilisé seul pour le score d'importance.

## Plan de score provisoire
1. Usage/participation (titularisations, minutes, apparitions): source à auditer encore.
2. Buts récents identifiés: signal complémentaire, pondération prudente, seulement sur matchs couverts.
3. Contributions autres que buts: données individuelles non confirmées.
4. Position/role: données PitchAPI lineups potentiellement utiles mais pas assez pour établir le rôle saisonnier.
5. Score global: « non évalué » tant que le minimum de données et un identifiant de joueur fiable ne sont pas présents.

## Suite nécessaire
- Auditer les payloads bruts de `get_match_shots` pour confirmer le schéma événementiel, player ID, type d'événement, minute et coverage.
- Établir un fichier d'agrégation par joueur/saison à partir des événements de buts, sans compter doublons ni événements non-goal.
- Ajouter des tests de couverture, identité, déduplication et données manquantes.
- Auditer une source supplémentaire pour minutes/titularisations/apparitions avant d'implémenter le score importance complet.
