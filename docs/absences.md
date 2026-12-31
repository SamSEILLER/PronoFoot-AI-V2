# Absences des joueurs (information seulement)

Aucun moteur n'utilise ces données : aucun λ ni pourcentage n'est modifié.

## Fonctionnement
1. Une tâche programmée de Claude, chaque matin, prend les 5 meilleurs matchs des 24 heures
   suivantes, tous championnats confondus, classés par V4 Lissé sur « plus de 1,5 but ».
2. Elle cherche sur le web les blessés, suspendus et incertains de ces matchs.
3. `python -m pronofoot.absences merge recherche.json` contrôle puis met à jour
   `data/processed/absences/absences.json`.
4. Le commit sur `main` déclenche la publication du site, qui affiche « Absences vérifiées ».

## Règles
- Chaque fait a une URL de source. Sans source, rien n'est ajouté.
- Un match n'est vérifié qu'une fois par la tâche.
- Une recherche vide et incomplète n'efface pas les absences déjà connues.
- L'historique est conservé pour tester plus tard les absences dans un moteur.
- Le classement sert seulement à choisir les matchs : il ne garantit aucun résultat.

## Commandes
```
python -m pronofoot.absences todo --top 5 --hours 24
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
