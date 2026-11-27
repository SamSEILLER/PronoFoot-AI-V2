# Versions du moteur de pronostic

## V1 — référence (23 novembre 2026)

- Identifiant : v1
- Commit de référence initiale : ab9f804b89849100f08b72f6c64be68287b57d37
- État du dépôt au gel de l'archive : 6fcc7318669cdd143cc65aa37410fa0f6f43ce09
- Modèle xG : venue_attack_defence_poisson_baseline_v1.
- Probabilité +1,5 : Poisson indépendant à partir de la somme des buts attendus.
- Sélection +1,5 : pick = probability >= 0.70.
- Marchés archivés : +1,5, +2,5 et BTTS.
- Fréquences : jusqu'aux 10 derniers matchs antérieurs, même compétition et même saison.
- Minimum d'échantillon pour les niveaux : 5 matchs par équipe.
- Lissage xG : prior de 5 matchs sur les moyennes domicile/extérieur de la compétition.
- Calibration : non calibré ; probabilités expérimentales, non validées.

Archive publique : data/prediction-history-v1.json dans le dépôt PronoFoot-AI-interface. Les prédictions restent inchangées ; les scores finaux sont complétés à mesure de leur disponibilité.

## V3 — expérimentation Over 1.5 avec Method C (27 novembre 2026)

- Identifiant : v3
- Méthode xG : Method C, moyenne arithmétique entre le taux d'attaque de l'équipe au lieu du match et le taux de défense adverse au même lieu.
- Lambda domicile : (attaque domicile équipe à domicile + défense extérieur adversaire) / 2.
- Lambda extérieur : (attaque extérieur équipe à l'extérieur + défense domicile adversaire) / 2.
- Statistiques : même compétition et même saison, strictement pré-match; sélection venue-specific avec fallback global puis compétition si nécessaire, comme le moteur de buts.
- Probabilité +1,5 : conservée, calcul Poisson indépendant sur lambda_total = lambda_domicile + lambda_extérieur.
- Fréquences récentes et tendance 5 derniers vs 5 précédents : conservées comme données descriptives/diagnostiques, elles ne déterminent plus les lambdas.
- Minimum : 2 matchs disponibles dans les statistiques sélectionnées pour chaque équipe; sinon INDISPONIBLE.
- Probabilité expérimentale non calibrée; aucune garantie de performance.
- Les prédictions restent pré-match et archivées séparément.

## Créer une V2 ou ultérieure

1. Créer un commit identifiable sur main et noter son SHA.
2. Changer l'identifiant de version dans le workflow de publication (ex. v2).
3. Restaurer uniquement l'archive de cette version (prediction-history-v2.json), ou démarrer une archive vide. Ne jamais réutiliser les snapshots V1 pour les prédictions V2.
4. Publier le fichier versionné correspondant.
5. Ajouter l'entrée correspondante dans data/prediction-history-index.json du dépôt interface : identifiant, libellé, archive, commit, date, modèle, seuils et différences.
6. Conserver toutes les archives précédentes. Ne jamais recalculer leurs prédictions.
7. Comparer V1 et V2 sur les mêmes matchs évalués, par marché et compétition.

## Règles de comparaison

- Comparer les mêmes matchs et les mêmes fenêtres temporelles.
- Garder les définitions de marchés et règles de règlement identiques.
- Distinguer probabilités annoncées et fréquences empiriques.
- Mesurer taux de réussite, calibration (Brier/log loss si probabilités disponibles), couverture et résultats par compétition.
- Ne pas conclure à une amélioration sur un petit échantillon.
- Une nouvelle version s'ajoute à la référence, elle ne la remplace pas.

Le catalogue des versions est data/prediction-history-index.json dans le dépôt interface. history.html permet de choisir la version et de consulter son archive.
