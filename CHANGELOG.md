# Changelog

## [1.3.0] — En test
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
