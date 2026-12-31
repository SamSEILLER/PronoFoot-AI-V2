# Absences des joueurs (information seulement)

Aucun moteur n'utilise ces données : aucun λ ni pourcentage n'est modifié.

## Fonctionnement
1. Une tâche programmée de Claude (chaque vendredi) cherche sur le web les blessés, suspendus
   et incertains des matchs de Premier League des 4 jours suivants.
2. `python -m pronofoot.absences merge recherche.json` contrôle le résultat puis met à jour
   `data/processed/absences/absences.json`.
3. Le commit sur `main` déclenche la publication habituelle : `data/absences.json` sur le site,
   affiché dans l'accordéon « Composition d'équipe ».

## Règles
- Chaque fait a une URL de source. Sans source, rien n'est ajouté.
- Une recherche vide et incomplète n'efface pas les absences déjà connues.
- Un match est retiré 3 jours après son coup d'envoi.

## Commandes
```
python -m pronofoot.absences todo --competition gb-premier-league --days 4
python -m pronofoot.absences merge recherche.json
```

## Format de `recherche.json`
```json
{"matches": [{"match_id": "…", "coverage": {"home": "issues_found", "away": "partial"},
  "facts": [{"player_name": "…", "team_side": "home", "category": "injury",
             "status": "unavailable", "confidence": "probable", "details": "…",
             "source_url": "https://…", "source_title": "…"}]}]}
```
- `coverage` : checked_no_issue, issues_found, partial, not_checked
- `category` : injury, suspension, coach_decision, doubtful, return, other
- `status` : available, unavailable, doubtful, unknown
- `confidence` : confirmed, probable, uncertain
