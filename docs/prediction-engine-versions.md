# Versions du moteur de pronostic

## V1 — référence (23 novembre 2026)

- Identifiant : v1
- Commit de référence initiale : ab9f804b89849100f08b72f6c64be68287b57d37
- État du dépôt au gel de l'archive : 6fcc7318669cdd143cc65aa37410fa0f6f43ce09
- **Aucun modèle xG ou Poisson n'est utilisé pour les critères de sélection V1.**
- Marché principal +1,5 : fréquence historique des matchs Over 1,5 de chacune des deux équipes.
- Fenêtre : jusqu'aux 10 derniers matchs valides strictement antérieurs au match à prédire.
- Filtrage : même compétition et même saison.
- Minimum : 2 matchs valides par équipe; sinon données insuffisantes.
- Seuil +1,5 : 70 % pour chacune des deux équipes.
- Sélection +1,5 : les deux équipes doivent atteindre ou dépasser 70 %.
- Marchés également calculés et archivés : +2,5 et BTTS, selon leurs fréquences historiques.
- Snapshots J-1 conservés; les prédictions archivées ne sont pas recalculées. Les scores finaux sont complétés à mesure de leur disponibilité.

Archive publique : data/prediction-history-v1.json dans le dépôt PronoFoot-AI-interface.
## V2 — expérimentation Over 1.5 avec Method C (27 novembre 2026)

- Identifiant : v2
- Méthode xG : Method C, moyenne arithmétique entre le taux d'attaque de l'équipe au lieu du match et le taux de défense adverse au même lieu.
- Lambda domicile : (attaque domicile équipe à domicile + défense extérieur adversaire) / 2.
- Lambda extérieur : (attaque extérieur équipe à l'extérieur + défense domicile adversaire) / 2.
- Statistiques : même compétition et même saison, strictement pré-match; sélection venue-specific avec fallback global puis compétition si nécessaire, comme le moteur de buts.
- Probabilité +1,5 : conservée, calcul Poisson indépendant sur lambda_total = lambda_domicile + lambda_extérieur.
- Fréquences récentes et tendance 5 derniers vs 5 précédents : conservées comme données descriptives/diagnostiques, elles ne déterminent plus les lambdas.
- Minimum : 2 matchs disponibles dans les statistiques sélectionnées pour chaque équipe; sinon INDISPONIBLE.
- Probabilité expérimentale non calibrée; aucune garantie de performance.
- Les prédictions restent pré-match et archivées séparément.

### Transition de version du 27 novembre 2026

- L'ancien moteur V2 à fréquences +1,5/+2,5/BTTS et son archive sont supprimés.
- Method C devient V2; l'archive V2 est initialisée proprement et ne reçoit aucun snapshot rétroactif.
- L'ancienne archive V3 Poisson est conservée sous `prediction-history-legacy-poisson.json`, hors catalogue et hors affichage. Elle ne doit pas être utilisée comme historique de la nouvelle V2.

## Créer une version ultérieure

1. Créer un commit identifiable sur main et noter son SHA.
2. Changer l'identifiant de version dans le workflow de publication (ex. v3).
3. Restaurer uniquement l'archive de cette version (prediction-history-v3.json), ou démarrer une archive vide. Ne jamais réutiliser les snapshots V1 pour les prédictions V2.
4. Publier le fichier versionné correspondant.
5. Ajouter l'entrée correspondante dans data/prediction-history-index.json du dépôt interface : identifiant, libellé, archive, commit, date, modèle, seuils et différences.
6. Conserver toutes les archives précédentes. Ne jamais recalculer leurs prédictions.
7. Comparer V1 et V2 sur les mêmes matchs évalués, selon les métriques pertinentes pour chaque version.

## Règles de comparaison

- Comparer les mêmes matchs et les mêmes fenêtres temporelles.
- Pour une comparaison V1/V2, comparer uniquement l'événement commun Over 1.5 sur les mêmes matchs; V1 est une fréquence catégorielle et V2 une probabilité Poisson.
- Distinguer probabilités annoncées et fréquences empiriques.
- Mesurer la couverture et le taux de réussite de V1; pour V2, mesurer Brier score, log loss, calibration, couverture et résultats par compétition.
- Ne pas conclure à une amélioration sur un petit échantillon.
- Une nouvelle version s'ajoute à la référence, elle ne la remplace pas.

Le catalogue des versions est data/prediction-history-index.json dans le dépôt interface. history.html permet de choisir la version et de consulter son archive.
