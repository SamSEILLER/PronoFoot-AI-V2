# Sécurité de reconstruction de la saison active

## Avant chaque reconstruction
Le workflow crée `artifacts/current-season-before-rebuild.zip` avant tout appel de reconstruction. L'archive couvre les fichiers normalisés de chaque compétition configurée, leurs fichiers bruts PitchAPI existants, les statistiques de saison et le rapport précédent. Le manifeste inclut taille et SHA-256 de chaque fichier.

Le workflow publie cette archive comme artefact GitHub Actions avec une rétention de 90 jours. La reconstruction ne doit pas démarrer si le snapshot ne peut pas être créé.

## Traçabilité
Chaque ligne normalisée produite par une reconstruction reçoit `rebuild_id` et `rebuilt_at_utc`. Le rapport global reprend le même identifiant et l'horodatage.

## Restauration
Télécharger l'artefact du run concerné puis lancer d'abord :

```bash
python -m pronofoot.restore_current_season current-season-before-rebuild.zip
```

Cette commande effectue un contrôle complet et affiche les fichiers concernés sans les modifier. Après vérification :

```bash
python -m pronofoot.restore_current_season current-season-before-rebuild.zip --apply
```

La restauration vérifie les chemins et le SHA-256 avant d'écrire chaque fichier, avec remplacement atomique fichier par fichier. Elle doit être exécutée dans une branche dédiée, puis contrôlée et publiée via pull request. Ne pas restaurer directement sur `main`.

## Limites
L'archive couvre les fichiers existants avant reconstruction ; elle ne supprime pas automatiquement les nouveaux fichiers apparus après le snapshot. La restauration est donc une remise en état des fichiers sauvegardés, pas un nettoyage général du dépôt.
