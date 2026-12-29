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

## Cours et exercices

Cliquez sur l’icône **AlgoCompiler**, puis ouvrez **Cours et exercices**. La loupe recherche un titre ou un chapitre. Chaque programme s’ouvre dans une copie de travail locale. Enregistrez votre copie pour reprendre le TP plus tard. Pour choisir un autre dossier, utilisez **Enregistrer sous** et gardez l’extension `.algo`.

Les dix chapitres du cours principal sont suivis du dossier **Approfondissements**. Les 74 exemples et les 30 exercices fonctionnent hors connexion. Les [58 programmes du site AlgoCompiler](https://github.com/hosniadilemp-a11y/AlgoCompiler/tree/34a2b137fb2a1f360a7afe799166f1c24d6f0ee8/examples) sont inclus.

| Chapitre | Sujet | Contenu |
|---|---|---|
| 01 | Les bases | 5 exemples |
| 02 | Tableaux et matrices | 9 exemples |
| 03 | Chaînes de caractères | 5 exemples |
| 04 | Fonctions et procédures | 7 exemples |
| 05 | Pointeurs et allocation dynamique | 11 exemples |
| 06 | Structures et enregistrements | 9 exemples |
| 07 | Fichiers binaires | 6 exemples |
| 08 | Listes chaînées | 4 exemples |
| 09 | Piles et files | 8 exemples |
| 10 | Exercices à compléter | 30 exercices |

| Approfondissements | Premier exemple | Deuxième exemple |
|---|---|---|
| 11 · Récursivité | PGCD par l’algorithme d’Euclide | Puissance rapide |
| 12 · Arbres binaires | Parcours infixe | Recherche dans un arbre binaire de recherche |
| 13 · Arbres généraux | Comptage des feuilles | Parcours préfixe |
| 14 · Graphes | Degrés entrants et sortants | Parcours en largeur |
| 15 · Hachage | Sondage linéaire | Chaînage |

### Compléter un exercice

1. Ouvrez **10 · Exercices à compléter** et choisissez un thème. Chaque thème propose deux exercices. Le thème 10 contient deux révisions qui combinent plusieurs notions.
2. Lisez la consigne et le résultat attendu dans les commentaires. Remplacez la première zone sélectionnée, par exemple `__1__`, par votre réponse.
3. Cliquez sur la flèche **Zone à compléter suivante** dans la barre de l’éditeur pour passer à la zone suivante. La commande est aussi disponible dans la palette. Les zones restantes apparaissent dans le panneau **Problèmes**.
4. Enregistrez et lancez le programme. Comparez sa sortie au résultat attendu, puis essayez d’autres données. Le compilateur signale les blancs restants. Il ne note pas les réponses.

## Chapitre 07 · Fichiers binaires

Déclarez `f : Fichier de Entier;`, puis affectez-lui le résultat de `Ouvrir`. Seuls le nom et le mode figurent entre les parenthèses. Les écritures `f := Ouvrir("notes.bin", Lecture);`, `f = Ouvrir("notes.bin", Lecture);` et `f <- Ouvrir("notes.bin", Lecture);` sont acceptées. Les programmes écrits avec la syntaxe d’ouverture de la version 1.4 restent utilisables. Les six exemples mis à jour s’ouvrent dans de nouvelles copies afin de préserver les anciennes.

Ouvrez **Corriger une note** et lancez le programme. Il crée trois fiches de 13 octets, corrige la deuxième, puis les relit. La ligne de l’étudiant 102 affiche 16.5 et Vrai. Placez un point d’arrêt sur la première lecture pour suivre le curseur dans **AlgoCompiler · Mémoire**. Pour voir le fichier après fermeture, utilisez **AlgoCompiler: Inspecter un fichier .bin** dans la palette de commandes ou l’icône de fichier dans la vue Cours et exercices.

~~~algo
Algorithme Modifier;
Var
    f : Fichier de Entier;
    x : Entier;
Debut
    f := Ouvrir("entiers.bin", Ecriture);
    Ecrire(f, 10, 20, 30);
    Fermer(f);

    f := Ouvrir("entiers.bin", MiseAJour);
    Pointer(f, Taille(Entier));
    Lire(f, x);
    Pointer(f, -Taille(x));
    Ecrire(f, x + 1);
    Fermer(f);

    f := Ouvrir("entiers.bin", Lecture);
    TantQue Non FinFichier(f) Faire
        Lire(f, x);
        Ecrire(x);
    FinTantQue;
    Fermer(f);
Fin.
~~~

Le résultat est **10 21 30**. La lecture et l’écriture reconnaissent un fichier en premier argument. Les appels habituels sans fichier conservent le clavier et la console.

| Mode | Comportement |
|---|---|
| Lecture | Lire un fichier existant à partir du début. |
| Ecriture | Créer le fichier ou remplacer son contenu. |
| MiseAJour | Lire et remplacer des valeurs existantes, sans écriture au-delà de la fin. |
| Ajout | Créer le fichier si nécessaire, puis écrire à la fin. |

- **Position(f)** indique le prochain octet de données, à partir de zéro. **TailleFichier(f)** donne le nombre d’octets de données. L’en-tête, les descriptions de types et les délimiteurs de blocs sont exclus.
- **Pointer(f, décalage)** avance ou recule d’un nombre entier d’octets en Lecture et MiseAJour. Seules les limites de valeurs et la fin sont autorisées. Pour revenir au début, utilisez **Pointer(f, -Position(f))**.
- Pour un type fixe, utilisez **Taille(Entier)** ou **Taille(Etudiant)**. Pour un tableau, une matrice ou un enregistrement variable, utilisez **Taille(variable)** avant modification. Pour des textes de longueur variable, mémorisez la position avant la lecture comme dans l’exemple 04.
- **Fichier de T** impose un type. Exemples de types acceptés — Entier, Reel, Booleen, Caractere, Chaine[30], Entier[3][3], Etudiant et ^Noeud. **Fichier** seul accepte plusieurs types successifs. Relisez-les dans leur ordre d’écriture.
- Le format AlgoCompiler **ABIN 1** réserve 4 octets aux entiers signés, 8 aux réels, 1 aux booléens et 4 aux caractères Unicode. Une chaîne fixe de N cases réserve 4 × N octets, terminateur inclus. Un champ Chaine sans dimension stocke sa longueur sur 4 octets puis son texte UTF-8. Les pointeurs sont reconstruits avec de nouvelles adresses. Pour conserver les liens entre plusieurs racines, sauvegardez-les dans un seul enregistrement.
- Utilisez un nom **.bin** relatif au répertoire du programme enregistré. L’extension reconnaît son propre format. Les fichiers sont limités à 32 Mio et 500 000 valeurs. Une ouverture en écriture remplace les données à la fermeture. Les changements non fermés sont validés à la fin normale du programme et abandonnés en cas d’erreur. Une fermeture déjà effectuée reste effective.

## Variables non initialisées

Depuis la version 1.6.0, la déclaration d'un entier sans affectation lui donne une valeur simulée aléatoire non nulle. Elle reste stable jusqu'à la première écriture. Pour commencer un calcul à zéro, écrivez explicitement `somme := 0;`.

~~~algo
Algorithme Initialisation;
Var somme : Entier;
Debut
    Ecrire(somme, somme);
    somme := 0;
    Ecrire(somme);
Fin.
~~~

Les deux premières valeurs sont identiques et la troisième vaut zéro. Relancez le programme pour observer d'autres valeurs. Pour reproduire une démonstration, réglez `algocompiler.initializationSeed` sur 42, puis rétablissez -1 pour varier les tirages. La commande Python accepte aussi `--seed 42` avec `--run`.

Les entiers et les réels reçoivent un nombre signé non nul, les booléens un tirage entre `Vrai` et `Faux`, les caractères et les chaînes des lettres dans la limite de leur capacité. Le compilateur réserve la fin de chaîne `#0`. Chaque case de tableau, de matrice et chaque champ de structure reçoit une valeur de son type. Un pointeur déclaré reste à `NIL` et un fichier reste fermé. Cette simulation ne lit aucune donnée de la mémoire physique.

L’inspecteur indique **Non initialisée** avant la première écriture. Pour les tableaux et les structures, l’indicateur concerne la variable entière. Remplir une seule case suffit donc à retirer cette indication. Pensez à initialiser toutes les cases utilisées.

## Pendant le TP

- **Suggestions** — `Ctrl+Espace` tient compte des paramètres et variables locales. Après `promo[i].`, `p^.` ou `p->suiv->`, choisissez un champ. Lors de la saisie de `Ouvrir`, choisissez le mode proposé après la virgule.
- **Appels** — sélectionnez une fonction, puis passez d’un argument à l’autre avec `Tab`. `Ctrl+Maj+Espace` rappelle le paramètre actif. Survolez un nom pour afficher son type, sa signature et le commentaire qui précède la déclaration.
- **Navigation** — `F12` va à la définition, `Maj+F12` montre les références et `Ctrl+Maj+O` affiche les symboles du document.
- **Modèles** — tapez `algo`, `tab`, `mat`, `chfixe`, `ficdecl`, `fichier`, `fonction`, `procedure`, `type`, `si`, `pour`, `tantque` ou `repeter`, puis validez la suggestion.
- **Diagnostic** — survolez le soulignement ou ouvrez le panneau Problèmes. `Ctrl+.` propose, selon le cas, un point-virgule, une correction du nom ou le remplacement de `=` par `:=`. La forme `f = Ouvrir(...)` reste admise.
- **Division** — `5 / 2` vaut `2.5`, même si les deux opérandes sont entières. Pour un quotient entier, utilisez `5 Div 2`, qui vaut `2`.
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
| `algocompiler.initializationSeed` | -1 | Changer les valeurs simulées à chaque exécution ou choisir un entier de 0 à 2147483647 pour les reproduire. |
| `algocompiler.maxSteps` | 1000000 | Budget d’événements Python par exécution. Une instruction peut produire plusieurs événements. |

[Programmes de test](https://github.com/hosniadilemp-a11y/vscode-algocompiler/tree/main/test_chapters) · [Signaler un problème](https://github.com/hosniadilemp-a11y/vscode-algocompiler/issues)

## Débogueur pédagogique

Enregistrez le fichier et cliquez sur **Déboguer pas à pas** dans l’éditeur. La ligne surlignée est la prochaine instruction à exécuter. La console de débogage affiche les sorties. Pour `Lire()`, saisissez la valeur dans la zone proposée par VS Code.

| Commande | Raccourci |
|---|---|
| Poser ou retirer un point d’arrêt sur une instruction | F9 |
| Continuer jusqu’au prochain arrêt | F5 |
| Avancer sans entrer dans la fonction | F10 |
| Entrer dans la fonction | F11 |
| Revenir à l’appelant | Maj+F11 |
| Arrêter | Maj+F5 |

Ouvrez **Exécuter et déboguer → AlgoCompiler · Mémoire**. Dans le programme de test 03, placez un point d’arrêt sur le dernier `Ecrire` pour examiner la diagonale de la matrice. Dans les programmes de test 08 à 10, suivez la liste, le sommet de la pile ou la tête de la file. Dans le programme de test 13, arrêtez-vous sur `Retourner(1)` pour voir les cinq appels de `Fact` et le programme principal. Les variables locales de chaque appel sont accessibles dans la pile standard de VS Code.

La vue graphique représente les données à chaque pause. Les adresses sont simulées. L’aperçu est limité à 12 × 16 cellules par grille, 32 maillons par chaîne et 64 blocs du tas. Le parcours des listes reconnaît les liens nommés `suiv`, `suivant` ou `next`. Les points d’arrêt ne s’appliquent qu’aux lignes exécutables du fichier lancé.
