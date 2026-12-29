import json
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DebugTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.proc = subprocess.Popen([sys.executable, "-Bu", str(ROOT / "python/debug_adapter.py")],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.cleanup)
        self.mail = queue.Queue()
        self.events = []
        self.seq = 0
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()
        self.request("initialize", adapterID="algocompiler", linesStartAt1=True)

    def read(self):
        while True:
            header = self.proc.stdout.readline()
            if not header:
                return
            size = int(header.split(b":")[1])
            self.proc.stdout.readline()
            self.mail.put(json.loads(self.proc.stdout.read(size)))

    def cleanup(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.reader.join(2)
        self.proc.stdout.close()
        logs = self.proc.stderr.read().decode()
        self.proc.stderr.close()
        self.assertNotIn("Traceback", logs)

    def until(self, condition):
        for i, entry in enumerate(self.events):
            if condition(entry):
                return self.events.pop(i)
        while True:
            try:
                entry = self.mail.get(timeout=8)
            except queue.Empty:
                self.fail(f"Adapter timed out, return code {self.proc.poll()}, events {str(self.events)[-500:]}")
            if condition(entry):
                return entry
            self.events.append(entry)

    def event(self, name):
        return self.until(lambda e: e.get("event") == name)["body"]

    def request(self, command, ok=True, **args):
        self.seq += 1
        raw = json.dumps({"type": "request", "command": command,
                          "arguments": args, "seq": self.seq}).encode()
        self.proc.stdin.write(f"Content-Length: {len(raw)}\r\n\r\n".encode() + raw)
        self.proc.stdin.flush()
        response = self.until(lambda e: e.get("request_seq") == self.seq)
        self.assertEqual(response["success"], ok, response)
        return response["body"] if ok else response["message"]

    def start(self, source, entry=True, stops=(), seed=-1):
        if isinstance(source, int):
            path = next((ROOT / "test_chapters").glob(f"{source:02}_*.algo"))
        else:
            path = Path(self.temp.name) / "démo test.algo"
            path.write_text(source, encoding="utf-8")
        self.path = str(path)
        self.request("launch", program=self.path, stopOnEntry=entry, initializationSeed=seed)
        self.event("initialized")
        points = self.request("setBreakpoints", source={"path": self.path},
                              breakpoints=[{"line": i} for i in stops])["breakpoints"]
        self.request("configurationDone")
        return points

    def stopped(self, expected, reason):
        self.assertEqual(self.event("stopped")["reason"], reason)
        memory = self.event("algoMemory")
        frames = self.request("stackTrace", threadId=1)["stackFrames"]
        self.assertEqual(frames[0]["line"], expected)
        self.assertEqual(frames[0]["source"]["path"], self.path)
        self.assertEqual(memory["stack"][0]["line"], expected)
        return memory

    def finish(self):
        self.request("continue", threadId=1)
        self.assertEqual(self.event("exited")["exitCode"], 0)
        self.event("terminated")
        self.request("disconnect")

    def test_step_over_in_out_breakpoint(self):
        points = self.start(5, True, [1, 33])
        self.assertEqual([p["verified"] for p in points], [False, True])
        self.stopped(28, "entry")
        self.request("stepIn", threadId=1)
        memory = self.stopped(8, "step")
        self.assertEqual(memory["stack"][0]["name"], "Factorielle")
        scope = self.request("scopes", frameId=1)["scopes"][0]
        variables = self.request("variables", variablesReference=scope["variablesReference"])["variables"]
        self.assertTrue(any(v["name"] == "n" and v["value"] == "5" for v in variables))
        self.request("stepOut", threadId=1)
        self.stopped(29, "step")
        self.request("continue", threadId=1)
        self.stopped(33, "breakpoint")
        self.request("next", threadId=1)
        self.stopped(34, "step")
        self.finish()

    def test_uninitialized_display_and_seed(self):
        self.start("Algorithme A;\nVar x:Entier;\nDebut\n x:=0;\n Ecrire(x);\nFin.", seed=42)

        def read_x():
            scope = self.request("scopes", frameId=1)["scopes"][0]
            items = self.request("variables", variablesReference=scope["variablesReference"])["variables"]
            return next(v["value"] for v in items if v["name"] == "x")

        self.stopped(4, "entry")
        self.assertIn("non initialisée", read_x())
        self.assertNotEqual(read_x().split()[0], "0")
        self.request("next", threadId=1)
        self.stopped(5, "step")
        self.assertEqual(read_x(), "0")
        self.finish()

    def test_breakpoint_file_alias(self):
        path = Path(self.temp.name) / "alias.algo"
        path.write_text("Algorithme A;\nDebut\n Ecrire(3);\nFin.", encoding="utf8")
        self.path = str(path)
        self.request("launch", program=self.path, stopOnEntry=False)
        self.event("initialized")
        for target, expected in [(path.with_name("other.algo"), False), (path.resolve(), True)]:
            result = self.request("setBreakpoints", source={"path": str(target)}, breakpoints=[{"line": 3}])
            self.assertEqual(result["breakpoints"][0]["verified"], expected)
        self.request("configurationDone")
        self.stopped(3, "breakpoint")
        self.finish()

    def test_binary_cursor(self):
        source = next((ROOT / "examples/Fichiers").glob("02_*.algo")).read_text(encoding="utf8")
        line = next(i for i, text in enumerate(source.splitlines(), 1) if text.strip().startswith("Lire(f, e)"))
        self.start(source, False, [line])
        f = self.stopped(line, "breakpoint")["files"][0]
        self.assertEqual((f["name"], f["position"], f["size"], f["next"]), ("f", 13, 39, 2))
        self.request("next", threadId=1)
        self.assertEqual(self.stopped(line + 1, "step")["files"][0]["position"], 26)
        self.finish()
        self.assertTrue((Path(self.temp.name) / "etudiants_tp.bin").exists())

    def test_recursion(self):
        self.start("""Fonction Fact(n : Entier) : Entier;
Debut
    Si n = 0 Alors
        Retourner(1);
    Sinon
        Retourner(n * Fact(n-1));
    Fsi
Fin;
Algorithme Test;
Debut
    Ecrire(Fact(4));
Fin.""", False, [4])
        state = self.stopped(4, "breakpoint")
        self.assertEqual([f["name"] for f in state["stack"]], ["Fact"] * 5 + ["Programme"])
        self.finish()
        self.assertIn("24", self.event("output")["output"])

    def test_matrix(self):
        self.start(3, False, [39])
        state = self.stopped(39, "breakpoint")
        grids = {v["name"]:v["data"] for v in state["grids"]}
        self.assertEqual(grids["T"][0][2], "29")
        self.assertEqual([grids["M"][k][k] for k in range(3)], ["1", "2", "3"])
        self.finish()

    def test_stack_nodes(self):
        self.start(9, False, [57])
        state = self.stopped(57, "breakpoint")
        chain = next(c for c in state["chains"] if c["name"] == "P.sommet")
        self.assertEqual([n["value"] for n in chain["nodes"]], ["30", "20", "10"])
        self.assertEqual(len(state["blocks"]), 3)
        self.finish()

    def test_queue_nodes(self):
        line = next(i for i, s in enumerate(next((ROOT/"test_chapters").glob("10*")).read_text().splitlines(), 1)
                    if "x := Defiler" in s)
        self.start(10, False, [line])
        state = self.stopped(line, "breakpoint")
        head = next(c for c in state["chains"] if c["name"] == "F.tete")
        self.assertEqual([n["value"] for n in head["nodes"]], ["100", "200", "300"])
        self.assertIn("F.queue", [a["name"] for a in state["arrows"]])
        self.finish()

    def test_interactive(self):
        self.start("Algorithme A;\nVar n: Entier;\nDebut\nLire(n);\nEcrire(n+1);\nFin.", False)
        self.event("algoInput")
        self.request("algoInput", value="41")
        self.assertIn("42", self.event("output")["output"])
        self.assertEqual(self.event("exited")["exitCode"], 0)

    def test_terminate(self):
        self.start(5)
        self.stopped(28, "entry")
        self.request("terminate")
        self.assertEqual(self.event("exited")["exitCode"], 130)

    def test_reject_invalid(self):
        path = next((ROOT / "test_chapters").glob("12_*.algo"))
        self.assertIn("Ligne 10", self.request("launch", ok=False, program=str(path)))

    def test_list(self):
        self.start(8, False, [42])
        state = self.stopped(42, "breakpoint")
        head = next(c for c in state["chains"] if c["name"] == "L")
        self.assertEqual([n["value"] for n in head["nodes"]], ["10", "20", "30"])
        self.finish()

    def test_pointer(self):
        self.start(7, False, [18, 22])
        state = self.stopped(18, "breakpoint")
        self.assertEqual(state["blocks"][0]["fields"], [["0", "100"]])
        self.assertEqual(state["arrows"][0]["target"], state["blocks"][0]["addr"])
        self.request("continue", threadId=1)
        state = self.stopped(22, "breakpoint")
        self.assertEqual(state["blocks"], [])
        self.assertEqual(state["arrows"][0]["target"], "NIL")
        self.finish()
