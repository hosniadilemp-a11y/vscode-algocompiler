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
