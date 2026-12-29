"""Regressions found while reviewing student programs and 1.5.0 executions."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_compiler
from compiler_cli import _compile_source
from compiler.binary_files import FileRuntime
from compiler.debugger import extract_runtime_snapshot


def program(declarations, statements):
    return f"Algorithme Audit;\n{declarations}\nDebut\n    {statements}\nFin."


class AuditTests(unittest.TestCase):
    execute = test_compiler.CompilerTests.execute

    def evaluate(self, source, seed=42, stdin="8"):
        code, errors = _compile_source(source)
        self.assertFalse(errors, errors)
        env = {"_algo_seed": seed, "_algo_runtime": FileRuntime, "input": lambda: stdin}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(code, "<string>", "exec"), env)
        return output.getvalue().strip(), env

    def test_uninitialized_types_and_containers(self):
        source = program("""Type Note = Enregistrement valeur:Reel; nom[8]:Chaine; Fin;
Var n, k:Entier; r:Reel; b:Booleen; c:Caractere; s[12], t[5]:Chaine;
a[8]:Entier; m[2][3]:Reel; mots[3][4]:Chaine; notes[3]:Note;
p:^Entier; f:Fichier de Entier;""", "Ecrire(n,n,k,r,b,c,s,t,p);")
        out, env = self.evaluate(source)
        self.assertEqual(out, self.evaluate(source)[0])
        self.assertNotEqual(out, self.evaluate(source, 5)[0])
        self.assertEqual(out.split()[0], out.split()[1])
        self.assertIs(type(env["n"]), int)
        self.assertNotEqual(env["n"], 0)
        self.assertIs(type(env["r"]), float)
        self.assertNotEqual(env["r"], 0.0)
        self.assertIs(type(env["b"]), bool)
        self.assertTrue(env["c"].isprintable() and len(env["c"]) == 1)
        self.assertGreater(len(set(env["a"])), 1)
        self.assertTrue(all(type(x) is float and x for row in env["m"] for x in row))
        self.assertIsNot(env["m"][0], env["m"][1])
        self.assertIsNot(env["notes"][0], env["notes"][1])
        self.assertTrue(all(type(e["valeur"]) is float for e in env["notes"]))
        for s in [env["s"], env["t"], *env["mots"], env["notes"][1]["nom"]]:
            self.assertGreater(s.index("#0"), 0)
        self.assertEqual(len(env["mots"][0]), 4)
        snapshot = extract_runtime_snapshot(env)
        self.assertEqual(snapshot["p"]["value"], "NIL")
        self.assertIn("Fermé", snapshot["f"]["value"])
        self.assertEqual({k for k, v in snapshot.items() if not v["initialized"]},
                         set("n k r b c s t a m mots notes".split()))

    def test_independent_local_invocations_and_explicit_zero(self):
        source = program("""Var x:Entier;
Procedure Afficher() Var x:Entier; Debut Ecrire(x,x); Fin;""",
                         "x:=0; Afficher(); Afficher(); Ecrire(x);")
        values, _ = self.evaluate(source)
        a, b, c, d, e = values.split()
        self.assertEqual((a, c, e), (b, d, "0"))
        self.assertNotEqual(a, c)

    def test_trace_before_and_after_first_write(self):
        source = program("""Var x,y,z,i:Entier; t[2]:Entier; p:^Entier;
Procedure Init(Var a:Entier) Debut a:=0; Fin;""",
                         "Ecrire(x); Init(x); p:=&y; p^:=0; Lire(z); Pour i:=0 a 1 Faire t[i]:=0; FinPour;")
        status, _, err, events = self.execute(source, stdin="0\n")
        self.assertEqual(status, 0, err)
        self.assertTrue(any(e.get("variables", {}).get("x", {}).get("initialized") is False for e in events))
        final = events[-1]["variables"]
        for name in ("x", "y", "z", "i", "t"):
            self.assertTrue(final[name]["initialized"], name)
        for name in ("x", "y", "z"):
            self.assertEqual(final[name]["value"], "0")

    def test_cli_seed_and_limit_without_trace(self):
        cli = str(test_compiler.ROOT / "python" / "compiler_cli.py")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "démo.algo"
            def run(body, seed):
                path.write_text(program("Var x:Entier;", body), encoding="utf8")
                return subprocess.run([sys.executable, "-B", cli, "--run", str(path), "--seed", str(seed),
                                       "--max-steps", "2000"], capture_output=True, timeout=10, encoding="utf8")
            source = "Ecrire(x);"
            self.assertEqual(run(source, 0).stdout, run(source, 0).stdout)
            self.assertNotEqual(run(source, 0).stdout, run(source, 1).stdout)
            failure = run("Pour x:=1 a 1000000 Faire x:=x; FinPour;", 42)
            self.assertEqual(failure.returncode, 1)
            self.assertIn("E4.1", failure.stderr)

    def test_names_and_assignment_diagnostics(self):
        for decl, body, code in [
            ("Var n:Entier;", "z:=1;", "E3.1"),
            ("", "Ecrire(z);", "E3.1"),
            ("Var a:Etudant;", "Ecrire(a);", "E3.type"),
            ("", "Ecrire(Taille(Ener));", "E3.type"),
            ("Const n=2;", "n:=3;", "E3.constante"),
            ("Const n=4;", "Lire(n);", "E3.constante"),
            ("Const n=4;", "Pour n:=1 a 4 Faire Ecrire(n); FinPour;", "E3.constante"),
            ("", "Lire(m);", "E3.1"),
            ("Var n:Entier; n:Reel;", "Ecrire(n);", "E3.doublon"),
            ("Var x:Entier;", "x = 5;", "E2.affectation"),
            ("", "Ecrire(Erruer(2));", "E5.inconnu"),
        ]:
            with self.subTest(declaration=decl, statement=body):
                _, errors = _compile_source(program(decl, body))
                self.assertIn(code, [e["code"] for e in errors], errors)
        _, errors = _compile_source(program("Var somme:Entier;", 'Ecrire("😀", sommee);'))
        self.assertEqual((errors[0]["line"], errors[0]["column"]), (4, 17))
        self.assertIn("« somme »", errors[0]["message"])

    def test_checks_call_sites_and_returns(self):
        fn = "Fonction Carre(x:Entier):Entier; Debut Retourner x*x; Fin;"
        proc = "Procedure Inc(Var x:Entier) Debut x:=x+1; Fin;"
        for decl, body, diagnostic in [
            (fn, "Ecrire(Carre());", "E5.nombre"),
            (fn, 'Ecrire(Carre("abc"));', "E5.argument"),
            (proc, "Inc(5);", "E5.var"),
            ("Const n=5; "+proc, "Inc(n);", "E5.var"),
            (fn.replace("Retourner x*x", "Ecrire(x)"), "Ecrire(Carre(4));", "E5.retour"),
            (fn.replace("x*x", '"ok"'), "Ecrire(Carre(4));", "E5.type"),
            ("", "Ecrire(SQRT(9, 4));", "E5.nombre"),
        ]:
            with self.subTest(statement=body, diagnostic=diagnostic):
                _, errors = _compile_source(program(decl, body))
                self.assertIn(diagnostic, [e["code"] for e in errors], errors)

    def test_division_and_case_insensitive_builtins(self):
        out, _ = self.evaluate(program("Const a=2, b=3; Var jusquau:ENTIER;",
            'jusquau:=a+b; Ecrire(5 / 2, jusquau / 2, 5 Div 2, SQRT(25), Souschaine("Algo",2,2));'))
        self.assertEqual(out, "2.5 2.5 2 5 lg")
        for op in ("Div", "Mod"):
            self.assertTrue(_compile_source(program("", f"Ecrire(5.5 {op} 2);"))[1])

    def test_bounds_and_literals(self):
        for decl, body in [
            ("Var a[0]:Entier;", "Ecrire(a);"), ("Var a[2.5]:Entier;", "Ecrire(a);"),
            ("Var a[3]:Entier;", "a[-1]:=1;"), ("Var a[3]:Entier;", "Ecrire(a[0.5]);"),
            ("Var a[3]:Entier;", 'a[1]:="a";'), ("Var m[2][2]:Entier;", "m[0][-1]:=1;"),
            ("Var s[8]:Chaine;", "Ecrire(s[-1]);"), ("Var c:Caractere;", "c:='ab';"),
            ("Var m[2][2]:Entier;", 'm[0][1]:="a";')
        ]:
            with self.subTest(decl=decl, body=body):
                self.assertTrue(_compile_source(program(decl, body))[1])
        for idx in (-1, 3):
            status, _, err, _ = self.execute(program("Var a[3]:Entier; i:Entier;",
                                                       f"i:={idx};\n    a[i]:=5;"))
            self.assertEqual(status, 1)
            self.assertIn("Ligne 5", err)

    def test_deep_copy_with_pointer_identity(self):
        source = program("""Type Point = Enregistrement x:Entier; lien:^Entier; Fin;
Var a[2], b[2]:Point; n:Entier;""",
            "n:=4; a[0].x:=4; a[0].lien:=&n; b:=a; b[0].x:=5; b[0].lien^:=7; Ecrire(a[0].x,n);")
        self.assertEqual(self.evaluate(source)[0], "4 7")

    def test_min_max_and_real_read(self):
        source = program("Var n, t[2]:Entier; r:Reel;",
            "t[0]:=3; t[1]:=7; n:=Min(t); r:=2; Lire(r); Ecrire(n,MAX(t),r);")
        self.assertEqual(self.evaluate(source, stdin="3.5")[0], "3 7 3.5")

    def test_reference_slots_and_local_addresses(self):
        source = program("""Type Cellule = Enregistrement n:Entier; Fin;
Var t[4]:Entier; m[2][2]:Entier; e:Cellule; g:Entier;
Procedure Init(Var x:Entier) Debut x:=12; Fin;
Procedure Transfert(Var arg:Entier) Debut Init(arg); Fin;
Procedure Locale()
Var x:Entier; p:^Entier;
Debut
    p:=&x; p^:=5; Ecrire(x); x:=6; Ecrire(p^);
    Init(x); Ecrire(x); Init(g);
Fin;""", "Transfert(t[1]); Init(m[0][1]); Init(e.n); Locale(); Ecrire(t[1],m[0][1],e.n,g);")
        out, env = self.evaluate(source)
        self.assertEqual(out, "5 6 12 12 12 12 12")
        self.assertFalse(env["_algo_pending"])

    def test_reference_containers_and_record_copy(self):
        source = program("""Type Cellule = Enregistrement n:Entier; Fin;
Var t[3]:Entier; chaineTest[10]:Chaine; e:Cellule;
Procedure Init(Var tab[3]:Entier, Var mot[10]:Chaine, Var cellule:Cellule)
Debut tab[1]:=5; mot:="ok"; cellule.n:=8; Fin;
Procedure Copie(val:Cellule, message[10]:Chaine)
Debut val.n:=20; message:="autre"; Fin;""",
                         "Init(t,chaineTest,e); Copie(e,chaineTest); Ecrire(t[1],chaineTest,e.n);")
        out, env = self.evaluate(source)
        self.assertEqual(out, "5 ok 8")
        self.assertFalse(env["_algo_pending"])

    def test_recursive_reference_parameter(self):
        source = program("""Var n:Entier;
Procedure Descendre(Var x:Entier)
Debut Si x>0 Alors x:=x-1; Descendre(x); Fsi Fin;""",
                         "n:=3; Descendre(n); Ecrire(n);")
        self.assertEqual(self.evaluate(source)[0], "0")

    def test_forward_call_and_reference_counter(self):
        source = program("""Var n:Entier;
Procedure Demo() Debut Initialiser(n); Fin;
Procedure Initialiser(Var compteur:Entier)
Debut Pour compteur:=1 a 3 Faire Ecrire(compteur); FinPour; Fin;""",
                         "Demo(); Ecrire(n);")
        self.assertEqual(self.evaluate(source)[0], "1 2 3 3")
        self.assertTrue(_compile_source(program("Var i:Reel;", "Pour i:=1 a 4 Faire Ecrire(i); FinPour;"))[1])

    def test_incomplete_return_and_nil_diagnostic(self):
        for decl, body, code in [
            ("Fonction F(n:Entier):Entier; Debut Si n>0 Alors Retourner 1; Fsi Fin;",
             "Ecrire(F(0));", "E5.retour"),
            ("Var p:^Entier;", "Ecrire(p^);", "E4.6")
        ]:
            status, _, err, _ = self.execute(program(decl, body))
            self.assertEqual(status, 1)
            self.assertIn(code, err)

    def test_invalid_references_and_indices(self):
        for decl, body in [
            ("Var x:Entier;", "Ecrire(x[0]);"),
            ("Var m[2][2]:Entier;", "m[0]:=5;"),
            ("Var _algo_pending:Entier;", "_algo_pending:=5;"),
            ("Var t[2]:Entier; Procedure Init(Var x:Entier) Debut x:=0; Fin;", "Init(5+t[1]);")
        ]:
            with self.subTest(decl=decl):
                self.assertTrue(_compile_source(program(decl, body))[1])
