"""Exercise the public Algo syntax, disk format and packaged teaching catalog."""
import contextlib
import io
import json
import os
import re
from collections import Counter
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from compiler_cli import _compile_source, cmd_run
from compiler.binary_files import FileError, FileRuntime
from compiler.bin_preview import inspect_binary


class FileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)

    def execute(self, source, stdin="", trace=False):
        path = self.dir / "essai élève.algo"
        path.write_text(source, encoding="utf8")
        out, errors = io.StringIO(), io.StringIO()
        old = sys.stdin
        sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors):
                result = cmd_run(str(path), "trace.jsonl" if trace else None)
        finally:
            sys.stdin = old
        self.assertEqual(result, 0, errors.getvalue())
        return " ".join(out.getvalue().split())

    def test_catalog(self):
        catalog = json.loads((ROOT / "examples/catalog.json").read_text(encoding="utf8"))
        self.assertEqual(len(catalog), 15)
        self.assertEqual([c["title"] for c in catalog[5:7]], ["Structures et enregistrements", "Fichiers binaires"])
        self.assertEqual([c["title"] for c in catalog[9:]], ["Exercices à compléter", "Récursivité",
                         "Arbres binaires", "Arbres généraux", "Graphes", "Hachage"])
        exercises = catalog[9]["examples"]
        self.assertEqual(Counter(ex["topic"] for ex in exercises), {i: 2 for i in range(1, 16)})
        self.assertEqual([len(c["examples"]) for c in catalog[10:]], [2] * 5)
        files = [ex["path"] for ch in catalog for ex in ch["examples"]]
        self.assertEqual(len(files), 104)
        self.assertEqual(len(set(files)), len(files))
        folder = ROOT / "examples"
        self.assertCountEqual(files, [p.relative_to(folder).as_posix() for p in folder.glob("*/*.algo")])
        for item in files:
            with self.subTest(example=item):
                path = folder / item
                data = "Ada\n20\n" if "Tutoriel_Bases" in item else "5\n2\n"
                source = path.read_text(encoding="utf-8-sig")
                if item.startswith("Exercices/"):
                    self.assertTrue(source.startswith("// "))
                    self.assertIn("// Résultat attendu", source)
                    markers = re.findall(r"__\d+__", source)
                    self.assertGreaterEqual(len(markers), 2)
                    self.assertEqual(markers, [f"__{n + 1}__" for n in range(len(markers))])
                    code, errors = _compile_source(source)
                    self.assertFalse(code)
                    self.assertEqual([e["code"] for e in errors], ["E2.exercice"] * len(markers))
                    for marker, error in zip(markers, errors):
                        line = source.splitlines()[error["line"] - 1]
                        self.assertTrue(line[error["column"] - 1:].startswith(marker))
                    continue
                if item.startswith("Fichiers/"):
                    self.assertIn('f := Ouvrir("', source)
                    self.assertNotIn('Ouvrir(f,', source)
                result = self.execute(source, data, item.startswith("Fichiers/"))
                if "// Résultat attendu → " in source:
                    expected = source.split("// Résultat attendu → ", 1)[1].splitlines()[0]
                    self.assertIn(expected, result)
                self.assertIn("Exécution terminée", result)
        preview = inspect_binary("etudiants_tp.bin")
        self.assertIn("39 octets", preview)
        self.assertIn("16.5", preview)
        self.assertIn("نور", inspect_binary("mots_tp.bin"))
        self.assertIn("Algèbre", inspect_binary("matrices_tp.bin"))
        self.assertIn("Graphe", inspect_binary("liste_tp.bin"))

    def test_open_assignment(self):
        for assign in (":=", "=", "<-"):
            with self.subTest(assign=assign):
                out = self.execute(f"""Algorithme Test;
Var f : Fichier de Entier; x : Entier;
Debut
    f {assign} Ouvrir("test.bin", Ecriture);
    x := 4;
    Ecrire(f, x + 5);
    Fermer(f);
    f {assign} ouvrir ("test.bin", Ajout);
    Ecrire(f, 12);
    Fermer(f);
    f {assign} OUVRIR("test.bin", MiseAJour);
    Pointer(f, Taille(x));
    Ecrire(f, 18);
    Fermer(f);
    f {assign} Ouvrir("test.bin", Lecture);
    Lire(f, x);
    Ecrire(x, x = 9);
    Lire(f, x);
    Ecrire(x, Position(f), FinFichier(f));
    Fermer(f);
Fin.""", trace=True)
                self.assertIn("9 Vrai 18 8 Vrai", out)

    def test_file_name_and_mode_as_variables(self):
        output = self.execute("""Algorithme Test;
Var f : Fichier de Entier; nom[30], mode[15] : Chaine; n : Entier;
Debut
    nom := "test_variable.bin";
    mode := "Ecriture";
    f = Ouvrir(nom, mode);
    Ecrire(f, 5);
    Fermer(f);
    f = Ouvrir(nom, Lecture);
    Lire(f, n);
    Ecrire(n, n / 2);
    Fermer(f);
Fin.""")
        self.assertIn("5 2.5", output)

    def test_open_in_procedure_and_scalar_references(self):
        output = self.execute("""Algorithme Passage;
Var f : Fichier de Entier; x, y : Entier;
Procedure Echanger(Var a : Entier, Var b : Entier)
Var tmp : Entier;
Debut tmp := a; a := b; b := tmp; Fin;
Procedure Charger(Var flux : Fichier de Entier, Var a : Entier, Var b : Entier)
Debut
    flux := Ouvrir("ref.bin", Lecture);
    Lire(flux, a);
    Fermer(flux);
    Lire(b);
    Echanger(a, b);
Fin;
Debut
    f := Ouvrir("ref.bin", Ecriture);
    Ecrire(f, 7);
    Fermer(f);
    Charger(f, x, y);
    Ecrire(x, y);
Fin.""", "25\n")
        self.assertIn("25 7", output)

    def test_markers_skip_literals_and_comments(self):
        source = """Algorithme Test;
Debut
    Ecrire("__1__"); // __2__
    # __3__
    Ecrire(__4__, __5__);
Fin."""
        _, errors = _compile_source(source)
        self.assertEqual([(e["line"], e["column"]) for e in errors], [(5, 12), (5, 19)])
        self.assertIn("__1__ 7 8", self.execute(source.replace("__4__", "7").replace("__5__", "8")))

    def test_typed_bytes_and_relative_moves(self):
        output = self.execute('''Algorithme Test;
Var f : Fichier de Entier; x : Entier;
Debut
    Ouvrir(f, "notes.bin", Ecriture);
    Écrire(f, 10, 20, 30);
    Fermer(f);
    Ouvrir(f, "notes.bin", MiseAJour);
    Pointer(f, 2*Taille(Entier));
    Lire(f, x);
    Ecrire(x, Position(f), FinFichier(f));
    Pointer(f, -2*Taille(x));
    Ecrire(f, -22);
    Ecrire(Position(f), TailleFichier(f));
    Fermer(f);
Fin.''')
        self.assertIn("30 12 Vrai 8 12", output)
        data = Path("notes.bin").read_bytes()
        self.assertEqual(data[-12:], struct.pack("<iii", 10, -22, 30))

    def test_mixed_across_processes(self):
        source = '''Algorithme Mixte;
Var f : Fichier; x : Entier; y : Reel; b : Booleen; c : Caractere; s[10] : Chaine;
Debut
    Ouvrir(f, "tout.bin", Ecriture);
    x := -55; y := 1.75; b := Vrai; c := 'ش'; s := "école";
    Ecrire(f,x,y,b,c,s); Fermer(f);
Fin.'''
        self.execute(source)
        second = source.split("Debut")[0] + '''Debut
    Ouvrir(f, "tout.bin", Lecture);
    Lire(f,x,y,b,c,s);
    Ecrire(x,y,b,c,s,Position(f),Taille(c),Taille(s));
    Fermer(f);
Fin.'''
        Path("lire.algo").write_text(second, encoding="utf8")
        p = subprocess.run([sys.executable, "-B", str(ROOT / "python/compiler_cli.py"), "--run",
                            str(self.dir / "lire.algo")], cwd=ROOT, capture_output=True, encoding="utf8", timeout=15)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("-55 1.75 Vrai ش école 57 4 40", p.stdout)

    def test_record_array_and_fixed_string(self):
        out = self.execute('''Algorithme Test;
Type Personne = Enregistrement Debut nom[8] : Chaine; n : Entier; Fin;
Var f : Fichier de Personne[2]; tab[2] : Personne;
Debut
    tab[0].nom := "Nora"; tab[0].n := 11;
    tab[1].nom := "أحمد"; tab[1].n := 17;
    Ouvrir(f, "a.bin", Ecriture); Ecrire(f, tab); Fermer(f);
    tab[1].n := 0;
    Ouvrir(f, "a.bin", Lecture); Lire(f, tab);
    Ecrire(tab[1].nom, tab[1].n, Position(f), Taille(tab));
Fin.''')
        self.assertIn("أحمد 17 72 72", out)

    def test_parameter_and_console(self):
        out = self.execute('''Algorithme A;
Var f : Fichier de Entier; x : Entier;
Procedure Sauver(Var fic : Fichier de Entier, n : Entier)
Debut Ecrire(fic, n); Fin;
Debut
    Ouvrir(f, "age.bin", Ecriture); Lire(x); Sauver(f,x);
    Ecrire(Position(f)); Fermer(f);
    Ouvrir(f, "age.bin", Lecture); Lire(f,x); Ecrire(x); Fermer(f);
Fin.''', "24\n")
        self.assertIn("4 24", out)

    def test_standalone_export(self):
        source = next((ROOT / "examples/Fichiers").glob("02_*")).read_text(encoding="utf8")
        code, errors = _compile_source(source)
        self.assertFalse(errors)
        self.assertFalse(Path("etudiants_tp.bin").exists())
        proc = subprocess.run([sys.executable, "-I", "-"], input=code, text=True,
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("102 16.5 Vrai", proc.stdout)
        self.assertIn("103 8.0 Faux", proc.stdout)

    def test_compile_diagnostics(self):
        for statement in ('Lire(f, r);', 'Ecrire(f, r);', 'Lire(f);', 'Ecrire(f);',
                          'Pointer(f, 1.5);', 'Ouvrir(f, "n.bin", Erreur);', 'Fermer(r);',
                          'f := Ouvrir(1, Lecture);', 'r = Ouvrir("n.bin", Lecture);',
                          'f := Ouvrir(f, "n.bin", Lecture);', 'f := Ouvrir("n.bin", 7);',
                          'f := Ouvrir();', 'Ouvrir("n.bin", Lecture);', 'f := f;'):
            with self.subTest(statement=statement):
                _, errs = _compile_source('Algorithme A; Var f : Fichier de Entier; r : Reel;\nDebut\n' +
                                         statement + '\nFin.')
                self.assertTrue(errs)
                self.assertEqual(errs[0]['line'], 3)
                self.assertIn("fichier", errs[0]['code'])

    def test_rollback_and_invalid_files(self):
        def create():
            return FileRuntime({"_algo_to_string": str, "Pointer": object, "_algo_heap_next_addr": 1}, {})
        p = Path("data.bin")
        with create() as rt:
            f = rt.handle("Entier")
            for name in ("../data.bin", "notes.algo", "/tmp/f.bin"):
                self.assertRaises(FileError, f.open, name, "Ecriture")
            self.assertRaises(FileError, f.open, p.name, "Lecture")
            f.open(p.name, "Ajout")
            self.assertTrue(f.eof())
            f.write("Entier", 42)
            self.assertRaises(FileError, f.move, -4)
            self.assertRaises(FileError, rt.handle("Entier").open, p.name, "Lecture")
            f.close()
            self.assertRaises(FileError, f.position)
            f.open(p.name, "Lecture")
            self.assertRaises(FileError, f.write, "Entier", 32)
            for offset in (-1, 1, 5):
                self.assertRaises(FileError, f.move, offset)
            self.assertEqual(f.position(), 0)
            with self.assertRaises(FileError):
                with f.read("Reel"):
                    pass
            self.assertEqual(f.position(), 0)
            with f.read("Entier") as n:
                self.assertEqual(n, 42)
            with self.assertRaises(FileError):
                with f.read("Entier"):
                    pass
            self.assertEqual(f.position(), 4)
        before = p.read_bytes()
        with self.assertRaises(FileError):
            with create() as rt:
                f = rt.handle("Entier")
                f.open(p.name, "Mise à jour")
                f.write("Entier", -3)
                f.write("Entier", 0)
        self.assertEqual(p.read_bytes(), before)
        for invalid in [before[:-1], b"foreign data", b"ABIN\x01\xff\xff\xff\xff"]:
            p.write_bytes(invalid)
            self.assertRaises(FileError, create().handle("Entier").open, p.name, "Lecture")
            self.assertEqual(p.read_bytes(), invalid)

    def test_typed_matrix_and_element(self):
        out = self.execute('''Algorithme A;
Var f : Fichier de Entier[2][2]; m[2][2] : Entier;
Debut
    m[0][0] := 1; m[0][1] := 2; m[1][0] := 3; m[1][1] := 4;
    Ouvrir(f,"mat.bin", Ecriture); Ecrire(f,m); Fermer(f);
    Ouvrir(f,"mat.bin", Lecture); Lire(f,m); Ecrire(m[1][0],Position(f)); Fermer(f);
Fin.''')
        self.assertIn("3 16",out)

    def test_graph_cycle_and_shared_nodes(self):
        out = self.execute('''Algorithme Graphe;
Type Noeud = Enregistrement Debut val : Entier; suiv : ^Noeud; Fin;
Type File = Enregistrement Debut tete, queue : ^Noeud; Fin;
Var f : Fichier de File; q : File; a, b : ^Noeud;
Debut
    a := Allouer(Taille(Noeud)); b := Allouer(Taille(Noeud));
    a->val := 24; b->val := 42; a->suiv := b; b->suiv := a;
    q.tete := a; q.queue := b;
    Ouvrir(f,"fifo.bin", Ecriture); Ecrire(f,q); Fermer(f);
    Ouvrir(f,"fifo.bin", Lecture); Lire(f,q); Fermer(f);
    a := q.tete; b := q.queue;
    Ecrire(a->val, b->val, a->suiv = b, b->suiv = a);
Fin.''')
        self.assertIn("24 42 Vrai Vrai", out)

    def test_pointer_and_nil(self):
        out = self.execute('''Algorithme Pointeurs;
Var f : Fichier de ^Entier; p : ^Entier; t[3] : Entier;
Debut
    t[0] := 2; t[1] := 5; t[2] := 8; p := &t[1];
    Ouvrir(f,"p.bin", Ecriture); Ecrire(f,p); p := NIL; Ecrire(f,p); Fermer(f);
    Ouvrir(f,"p.bin", Lecture);
    Lire(f,p); Ecrire(p^, (p + 1)^);
    Lire(f,p); Ecrire(p = NIL); Fermer(f);
Fin.''')
        self.assertIn("5 8 Vrai",out)

