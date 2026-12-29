# Changelog

## [1.6.0] - 2026-12-29

- Les variables non initialisées prennent des valeurs simulées aléatoires selon leur type. L’inspecteur et le débogueur indiquent leur état. Le réglage `initializationSeed` permet de reproduire un TP.
- La division `/` donne un réel. Utilisez `Div` pour obtenir le quotient entier. Les affectations de tableaux et d’enregistrements copient les valeurs tout en conservant les cibles des pointeurs.
- Le compilateur signale notamment les noms inconnus, doublons, écritures dans une constante, erreurs d’indice, d’argument et de retour. Les erreurs d’exécution indiquent la ligne du programme Algo.
- IntelliSense suit les portées, les champs imbriqués, les types et les modes de fichier. Aide aux paramètres, survol, définitions, références, plan du document, modèles de déclaration et corrections rapides.
- Les paramètres par référence conservent leur cible dans les appels imbriqués et récursifs. Les écritures via un pointeur sur une variable locale mettent à jour sa valeur.
- Le débogueur reconnaît les chemins courts sous Windows et les points d’arrêt sur une lecture binaire avec les versions anciennes de Python.
- Trois exemples du cours ont été corrigés. Le budget d’exécution reste actif sans fichier de trace.

## [1.5.0] - 2026-12-29

- Ouvrez un fichier avec `f := Ouvrir("notes.bin", Lecture);`. Les variantes avec `=` et `<-` sont aussi acceptées. Les suggestions et le modèle `fichier` suivent cette syntaxe.
- Le chapitre 07 sur les fichiers suit le chapitre 06 sur les structures. Le chapitre 05 réunit pointeurs et allocation dynamique.
- Le chapitre 10 contient 30 exercices à compléter avec consignes et résultats attendus. La flèche de l’éditeur sélectionne la zone suivante.
- Cinq chapitres d’approfondissement portent sur la récursivité, les arbres binaires, les arbres généraux, les graphes et le hachage. Les 74 exemples sont disponibles hors connexion.
- Correction de la lecture des paramètres scalaires passés par référence et de la détection du type des expressions numériques lors de l’écriture dans un fichier.

## [1.4.0] - 2026-12-29

- 64 exemples hors connexion organisés en dix chapitres dans la barre latérale.
- Fichiers binaires typés et mixtes, modes Lecture, Ecriture, MiseAJour et Ajout.
- Lire et Ecrire avec un fichier en premier argument. Pointer accepte un décalage relatif en octets avec Taille(Type) ou Taille(variable).
- Aperçu en lecture seule, curseur visible dans le débogueur et six exercices de fichiers.
- Les caractères Unicode et les cases des chaînes fixes utilisent quatre octets. Les adresses simulées des variables suivantes peuvent donc changer.
- Le débogueur de la branche 1.3.0 est intégré à cette version.

## [1.3.0] — Version de test
- Débogueur natif pour les fichiers Algo avec points d’arrêt, pas à pas et pile d’appels.
- Affichage des tableaux, matrices, pointeurs, listes, piles et files à chaque arrêt.
- Saisie interactive dans le débogueur et exemple de factorielle récursive.

## [1.2.1] - 2026-12-28
- Complétion des blocs Var, enregistrements et pointeurs. Formatage du document et indentation automatique.
- Diagnostics en français et correction du point-virgule après vérification.
- Prise en charge de la soustraction sans espace, des constantes numériques, du passage de tableaux aux procédures sur pointeurs et de l’écriture via une adresse calculée.
- Budget d’exécution configurable, indépendant de l’historique de 500 instantanés.
- Tests du compilateur, des exemples de cours et de l’éditeur.

## [1.1.0] - 2026-12-07
- Added dedicated **AlgoCompiler** icon in the VS Code left Activity Bar.
- Added **Inspecteur de Variables** sidebar panel (`Variable`, `Valeur`, `Adresse`, `Type`, `Taille`) matching the AlgoCompiler web IDE.
- Shows declared variables (`@adresse`, type, taille) automatically while editing `.algo` files.
- Added live runtime memory tracing during `--run` (supports scalars, arrays/matrices, `Enregistrement` records, pointers, and dynamic `Allouer`/`Liberer` heap blocks, plus interactive `Lire()` updates).
- Added step-by-step execution trace scrubber (`◀` / `▶` and slider) with change highlighting.

## [1.0.0] - 2026-12-01
- Initial release of AlgoCompiler for Visual Studio Code.
- Added TextMate syntax grammar, language configuration, and snippets for `.algo` files.
- Bundled standalone AlgoCompiler Python compiler + `ply` (zero `pip install`).
- Added one-click Run Algo (`Ctrl+Alt+R`), Check Syntax & Types, and Show Generated Python commands.
- Added live `DiagnosticCollection` error squiggles on open, type, and save.
- Added IntelliSense completion (including `Enregistrement` field suggestions) and French hover documentation.
