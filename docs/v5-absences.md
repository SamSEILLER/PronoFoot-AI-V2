# V5 : V4 Lissé avec les absences (expérimental)

- λ V5 = λ V4 × (1 − 0,5 × part des buts de l'équipe marqués par les absents), baisse limitée à 25 %.
- Seul un absent ayant marqué lors des 6 derniers matchs de son équipe est pénalisé.
- Les buts contre son camp ne comptent pas comme des buts du joueur.
- Un incertain compte pour moitié. Moins de 5 buts enregistrés pour l'équipe : pas de correction.
- Seuls les matchs dont les absences ont été relevées avant le coup d'envoi sont calculés.
- Limites : les absences de défenseurs et de gardiens ne comptent pas ; V4 n'est pas modifié.
- Le coefficient 0,5 est une hypothèse. Comparer V4 et V5 après plusieurs centaines de matchs.

Calcul : `python -m pronofoot.v5_absences` (lancé à chaque publication du site).
Le résultat se recalcule à partir de l'historique des absences : rien à sauvegarder.
