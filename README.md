# AlgoCompiler pour Visual Studio Code

Écrivez et exécutez vos algorithmes en français dans des fichiers `.algo`. Python 3.8 ou plus récent suffit. Le compilateur et PLY sont inclus.

## Premier programme

Créer `bonjour.algo`, enregistrer puis cliquer sur **▶ Run Algo** ou utiliser `Ctrl+Alt+R` (`Cmd+Alt+R` sur Mac).

~~~algo
Algorithme Bonjour;
Var
    nom[50] : Chaine;
Debut
    Ecrire("Votre nom ?");
    Lire(nom);
    Ecrire("Bonjour ", nom, " !");
Fin.
~~~

## Pendant le TP

- **Suggestions** — `Ctrl+Espace` complète les variables, procédures, fonctions et champs après `e.` ou `p->`. Les modèles `algo`, `pour`, `si`, `sisinon`, `tantque`, `repeter`, `fonction`, `procedure`, `type` et `arenabot` fonctionnent avec `Tab`.
- **Diagnostic** — survolez le soulignement ou ouvrez le panneau Problèmes. Pour un point-virgule manquant, `Ctrl+.` propose une correction si elle permet de compiler.
- **Formatage** — utilisez la commande *Mettre le document en forme* pour réindenter le code.
- **Mémoire** — cliquez sur AlgoCompiler dans la barre d’activité pour suivre les valeurs, les adresses simulées et le tas. Les commandes de relecture parcourent jusqu’à 500 instantanés, état final compris.
- **Python** — utilisez *AlgoCompiler: Show Generated Python Code* pour examiner la traduction.

L’exécution est locale. Lancez uniquement les programmes de confiance. Le terminal attend les entrées de `Lire()`. Utilisez `Ctrl+C` pour interrompre un programme.

## Réglages

| Option | Valeur initiale | Rôle |
|---|---|---|
| `algocompiler.pythonPath` | vide | Chemin de Python. Par défaut `python` sous Windows et `python3` ailleurs. |
| `algocompiler.checkOnType` | `true` | Vérifier le code pendant la saisie. |
| `algocompiler.compileTimeoutMs` | 5000 | Délai maximal des vérifications en millisecondes. |
| `algocompiler.maxSteps` | 1000000 | Budget d’événements Python pour une exécution avec inspection. Une instruction peut produire plusieurs événements. |

[Exemples de cours](https://github.com/hosniadilemp-a11y/vscode-algocompiler/tree/main/test_chapters) · [Signaler un problème](https://github.com/hosniadilemp-a11y/vscode-algocompiler/issues)

## Débogueur pédagogique — version 1.3.0 en test

Enregistrez le fichier et cliquez sur **Déboguer pas à pas** dans l’éditeur. La ligne surlignée est la prochaine instruction à exécuter. La console de débogage affiche les sorties. Pour `Lire()`, saisissez la valeur dans la zone proposée par VS Code.

| Commande | Raccourci |
|---|---|
| Poser ou retirer un point d’arrêt sur une instruction | F9 |
| Continuer jusqu’au prochain arrêt | F5 |
| Avancer sans entrer dans la fonction | F10 |
| Entrer dans la fonction | F11 |
| Revenir à l’appelant | Maj+F11 |
| Arrêter | Maj+F5 |

Ouvrez **Exécuter et déboguer → AlgoCompiler · Mémoire**. Au chapitre 3, placez un point d’arrêt sur le dernier `Ecrire` pour examiner la diagonale de la matrice. Dans les chapitres 8 à 10, suivez la liste, le sommet de la pile ou la tête de la file. Au chapitre 13, arrêtez-vous sur `Retourner(1)` pour voir les cinq appels de `Fact` et le programme principal. Les variables locales de chaque appel sont accessibles dans la pile standard de VS Code.

La vue graphique représente les données à chaque pause. Les adresses sont simulées. L’aperçu est limité à 12 × 16 cellules par grille, 32 maillons par chaîne et 64 blocs du tas. Le parcours des listes reconnaît les liens nommés `suiv`, `suivant` ou `next`. Les points d’arrêt ne s’appliquent qu’aux lignes exécutables du fichier lancé.
