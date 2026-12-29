# Tester et distribuer AlgoCompiler

Prérequis pour le développement et la CI — Node.js 24.5 ou plus récent et Python 3.12. L’extension installée embarque PLY et nécessite uniquement Python 3.8 ou plus récent.

1. Installer les dépendances avec `npm ci --ignore-scripts`.
2. Exécuter `npm test` pour vérifier les 74 exemples, les diagnostics des 30 exercices et les régressions.
3. Lancer `npm run test:host` dans une session graphique ou `xvfb-run -a npm run test:host` sur un serveur Linux. Le premier essai télécharge VS Code.
4. Créer le fichier VSIX avec `npm run package`. Pour un essai en salle de TP, choisir **Extensions → … → Installer à partir d’un VSIX** dans un profil de test.
5. Vérifier `Lire()` et `Ecrire()` dans le terminal, les champs sur `e.` et `curr->` dans les fichiers de test 06 et 08. Dans le fichier de test 12, appliquer la correction du point-virgule avec `Ctrl+.`.
6. Ouvrir **Cours et exercices → 07 → Corriger une note**. Vérifier la moyenne de 16.5 pour la fiche 102 puis les 39 octets dans l’aperçu du fichier.
7. Ouvrir **10 → 01 → Convertir une durée**. Vérifier la sélection du premier blanc et le passage au deuxième avec la flèche. Enregistrer une réponse, rouvrir la copie et vérifier la sélection du blanc restant.
8. Développer **Approfondissements** et vérifier les cinq chapitres 11 à 15.

## Publication

Les branches de test et les demandes de fusion produisent uniquement un paquet de test. Le workflow de publication est réservé aux tags de version correspondant à `package.json` sur un commit intégré à `main`.

Pour activer la publication sans jeton permanent, depuis [la gestion des éditeurs](https://marketplace.visualstudio.com/manage), sélectionner **algocompiler**, puis **Trusted Publishing**. Associer le compte GitHub propriétaire, le dépôt `vscode-algocompiler` et le fichier `publish.yml`. Laisser le champ environnement vide. Restreindre les tags de version aux responsables des publications.

Après validation de la version, créer le tag `vX.Y.Z` sur le commit concerné de `main` et pousser ce tag. Vérifier l’exécution dans Actions et l’historique public du Marketplace. Une autre possibilité est de téléverser le VSIX validé avec l’action **Update** de l’extension existante. Ne jamais publier le paquet de la branche de test.
