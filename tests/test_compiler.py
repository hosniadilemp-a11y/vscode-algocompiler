import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
import compiler_cli as cli


class CompilerTests(unittest.TestCase):
    def execute(self, source, budget=1000000, stdin=""):
        with tempfile.TemporaryDirectory() as temp:
            file, trace = Path(temp) / "élève 1.algo", Path(temp) / "trace.jsonl"
            file.write_text(source, encoding="utf-8")
            old_stdin = sys.stdin
            out, err = io.StringIO(), io.StringIO()
            try:
                sys.stdin = io.StringIO(stdin)
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    status = cli.cmd_run(str(file), str(trace), budget)
            finally:
                sys.stdin = old_stdin
            events = [json.loads(line) for line in trace.read_text(encoding='utf-8').splitlines()]
            return status, " ".join(out.getvalue().split()), err.getvalue(), events

    def test_chapters(self):
        expected = ["estGrand = Vrai", "Somme(1..10) = 55", "Trace de M = 6",
                    "Ada Lovelace", "a = 99 , b = 10", "Alan Turing", "p = NIL",
                    "-> 10 -> 20 -> 30", "(LIFO) = 30 | Restants = 2",
                    "(FIFO) = 100 | Restants = 2", "Bot Territory Arena pret."]
        for number, text in enumerate(expected, 1):
            with self.subTest(chapter=number):
                file = next((ROOT / "test_chapters").glob(f"{number:02}_*.algo"))
                source = file.read_text(encoding="utf-8")
                generated, errors = cli._compile_source(source)
                self.assertEqual(errors, [])
                compile(generated, file.name, "exec")
                status, stdout, stderr, history = self.execute(source)
                self.assertEqual(status, 0, stderr)
                self.assertIn(text, stdout)
                self.assertEqual(history[-1]["type"], "done")

    def test_semicolon(self):
        source = next((ROOT / "test_chapters").glob("12_*.algo")).read_text(encoding="utf-8")
        for comment in ("", "  // correction", " # correction\n\n    // ligne intermédiaire"):
            bad = source.replace("x := 10", "x := 10"+comment)
            _, errors = cli._compile_source(bad)
            self.assertEqual(len(errors), 1)
            d = errors[0]
            self.assertEqual((d["code"], d["line"], d["column"]), ("E2.semicolon", 10, 12))
            self.assertEqual(cli._compile_source(bad.replace("x := 10", "x := 10;"))[1], [])

    def test_invalid_statement(self):
        _, errors = cli._compile_source("Algorithme A;\nDebut\nEcrire(;\nFin.")
        self.assertTrue(errors)
        self.assertNotIn("E2.semicolon", [e["code"] for e in errors])
        self.assertEqual(errors[0]["type"], "Syntaxe")

    def test_limit_independent_of_replay(self):
        code = """Algorithme A;
Var i,s : Entier;
Debut s := 0; Pour i := 1 a 30000 Faire s := s+1; FinPour; Ecrire(s); Fin."""
        status, stdout, stderr, events = self.execute(code)
        self.assertEqual(status, 0, stderr)
        self.assertIn("30000", stdout)
        self.assertLessEqual(len(events), 502)
        self.assertEqual(events[-1]["variables"]["s"]["value"], "30000")

    def test_loop_guard(self):
        code = "Algorithme A; Var i:Entier; Debut i:=0; TantQue Vrai Faire i:=i+1; FinTantQue; Fin."
        status, _, err, events = self.execute(code, 3000)
        self.assertEqual(status, 1)
        self.assertIn("E4.1", err)
        self.assertEqual(events[-1]["type"], "error")

    def test_array_pointer(self):
        code = """Procedure Remplir(p : ^Entier)
Debut p^ := 42; Fin;
Algorithme Test;
Var T[3] : Entier;
Debut Remplir(T); (T + 1)^ := 12; Ecrire(T[0], T[1]); Fin."""
        status, stdout, err, _ = self.execute(code)
        self.assertEqual(status, 0, err)
        self.assertIn("42 12", stdout)

    def test_constant_subtraction(self):
        status, stdout, err, _ = self.execute("Algorithme C; Const n = 5; Debut Ecrire(2*n-1, n-1); Fin.")
        self.assertEqual(status, 0, err)
        self.assertIn("9 4", stdout)

    def test_interactive(self):
        code = "Algorithme A; Var x : Entier; Debut Lire(x); Ecrire(x+1); Fin."
        status, stdout, err, events = self.execute(code, stdin="41\n")
        self.assertEqual(status, 0, err)
        self.assertIn("42", stdout)
        self.assertTrue(any(e.get("waitingInput") for e in events))
