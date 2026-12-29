"""Debug Adapter Protocol for AlgoCompiler, one local program per process."""
from itertools import islice
import json
import os
from pathlib import Path
import re
import sys
import threading

from compiler_cli import _compile_source, _wrap_arena_bot_if_needed
from compiler.french_exception_translator import source_error
from compiler.binary_files import FileRuntime
from compiler.memory import build_memory, describe, visible

SOURCE_NAME = "<algocompiler>"


class Cancelled(BaseException):
    pass


class Adapter:
    def __init__(self):
        self.output = sys.stdout.buffer
        self.lock = threading.Lock()
        self.seq = 0
        self.program = None
        self.source = {}
        self.lines = {}
        self.breakpoints = set()
        self.frames = []
        self.refs = {}
        self.action = "stepIn"
        self.depth = 0
        self.steps = 0
        self.max_steps = 1000000
        self.cancelled = False
        self.resume = threading.Event()
        self.input_ready = threading.Event()
        self.waiting = False
        self.paused = False
        self.started = False
        self.pause_requested = False

    def send(self, **message):
        with self.lock:
            self.seq += 1
            payload = json.dumps(dict(message, seq=self.seq), ensure_ascii=False).encode("utf-8")
            self.output.write(f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii") + payload)
            self.output.flush()

    def event(self, name, **body):
        self.send(type="event", event=name, body=body)

    def response(self, request, body=None, error=None):
        self.send(type="response", request_seq=request["seq"], command=request["command"],
                  success=error is None, message=error or "", body=body or {})

    def load(self, args):
        path = Path(args["program"]).resolve()
        if path.suffix.lower() != ".algo":
            raise ValueError("Sélectionnez un fichier .algo enregistré.")
        text = path.read_text(encoding="utf-8-sig")
        generated, errors = _compile_source(text, debug_lines=True)
        if errors:
            problem = errors[0]
            raise ValueError(f"Ligne {problem['line']} — {problem['message']}")
        _, offset = _wrap_arena_bot_if_needed(text)
        last = len(text.splitlines())
        self.lines = {}
        for i, line in enumerate(generated.split("\n"), 1):
            match = re.search(r"  # @algo (\d+)$", line)
            if match and 0 < int(match[1]) - offset <= last:
                self.lines[i] = int(match[1]) - offset
        # Preserve the editor spelling (including short Windows paths and symlinks).
        self.source = {"name": Path(args["program"]).name, "path": os.path.abspath(args["program"])}
        self.program = compile(generated, SOURCE_NAME, "exec")
        self.max_steps = max(1000, min(50000000, int(args.get("maxSteps", 1000000))))
        seed = args.get("initializationSeed", -1)
        self.seed = seed if isinstance(seed, int) and seed >= 0 else None
        self.action = "stepIn" if args.get("stopOnEntry", True) and not args.get("noDebug") else "continue"
        os.chdir(path.parent)

    def store(self, value, pending=()):
        if not isinstance(value, (dict, list)) or not value:
            return 0
        key = len(self.refs) + 1
        self.refs[key] = (value, pending)
        return key

    def variables(self, args):
        data, pending = self.refs.get(args["variablesReference"], ({}, ()))
        items = data.items() if isinstance(data, dict) else enumerate(data)
        start = max(0, args.get("start") or 0)
        count = min(1000, args.get("count") or 1000)
        values = []
        for name, value in islice(items, start, start + count):
            item = {"name": str(name), "value": describe(value), "variablesReference": self.store(value)}
            if name in pending:
                item["value"] += "  (non initialisée)"
            if isinstance(value, list):
                item["indexedVariables"] = len(value)
            values.append(item)
        return {"variables": values}

    def stack(self):
        return [{"id": i + 1, "name": "Programme" if f.f_code.co_name == "<module>" else f.f_code.co_name,
                 "line": self.lines.get(f.f_lineno, 1), "column": 1, "source": self.source}
                for i, f in enumerate(self.frames)]

    def read_input(self, prompt=""):
        self.input_ready.clear()
        self.waiting = True
        self.event("algoInput", prompt=str(prompt) or "Valeur attendue par Lire()")
        self.input_ready.wait()
        self.waiting = False
        if self.cancelled:
            raise Cancelled()
        return self.answer

    def trace(self, frame, event, arg):
        if frame.f_code.co_filename != SOURCE_NAME:
            return None
        if self.cancelled:
            raise Cancelled()
        if event != "line" or frame.f_lineno not in self.lines:
            return self.trace
        self.steps += 1
        if self.steps > self.max_steps:
            raise TimeoutError()
        line = self.lines[frame.f_lineno]
        hit = line in self.breakpoints
        if not hit and self.action == "continue" and not self.pause_requested:
            return self.trace
        frames, cursor = [], frame
        while cursor is not None:
            if cursor.f_code.co_filename == SOURCE_NAME and cursor.f_lineno in self.lines:
                frames.append(cursor)
            cursor = cursor.f_back
        if not self.pause_requested and not hit:
            if self.action == "next" and len(frames) > self.depth:
                return self.trace
            if self.action == "stepOut" and len(frames) >= self.depth:
                return self.trace
        reason = "breakpoint" if hit else "pause" if self.pause_requested else "entry" if self.steps == 1 else "step"
        self.pause_requested = False
        self.frames = frames
        self.refs.clear()
        self.resume.clear()
        self.paused = True
        stack = [{"name": f["name"], "line": f["line"]} for f in self.stack()]
        self.event("algoMemory", **build_memory(frame, stack))
        self.event("stopped", reason=reason, threadId=1, allThreadsStopped=True)
        self.resume.wait()
        if self.cancelled:
            raise Cancelled()
        return self.trace

    def execute(self):
        status = 0
        def write(*items, sep=" ", end="\n", **_):
            self.event("output", category="stdout", output=sep.join(map(str, items)) + end)
        env = {"__name__": "__main__", "_algo_runtime": FileRuntime, "_algo_seed": self.seed, "input": self.read_input, "print": write}
        try:
            sys.settrace(self.trace)
            exec(self.program, env)
        except Cancelled:
            status = 130
        except Exception as exc:
            status = 1
            self.event("output", category="stderr", output=source_error(exc, self.lines, SOURCE_NAME) + "\n")
        finally:
            sys.settrace(None)
            self.frames.clear()
            self.refs.clear()
            self.event("exited", exitCode=status)
            self.event("terminated")

    def dispatch(self, request):
        cmd = request["command"]
        args = request.get("arguments") or {}
        reply = lambda body=None: self.response(request, body)
        if cmd == "initialize":
            reply({"supportsConfigurationDoneRequest": True, "supportsTerminateRequest": True})
        elif cmd == "launch":
            self.load(args)
            reply()
            self.event("initialized")
        elif cmd == "setBreakpoints":
            source = args["source"].get("path", "")
            try:
                same = bool(source and self.source) and os.path.samefile(source, self.source["path"])
            except (OSError, ValueError):
                same = False
            valid = set(self.lines.values()) if same else set()
            points = [{"line": bp["line"], "verified": bp["line"] in valid} for bp in args.get("breakpoints", [])]
            if same:
                self.breakpoints = {bp["line"] for bp in points if bp["verified"]}
            reply({"breakpoints": points})
        elif cmd == "configurationDone" and self.program is not None and not self.started:
            self.started = True
            reply()
            threading.Thread(target=self.execute, daemon=True).start()
        elif cmd == "threads":
            reply({"threads": [{"id": 1, "name": "AlgoCompiler"}]})
        elif cmd == "stackTrace":
            stack = self.stack()
            start = args.get("startFrame", 0)
            reply({"stackFrames": stack[start:start + (args.get("levels") or len(stack))],
                   "totalFrames": len(stack)})
        elif cmd == "scopes":
            frame = self.frames[args["frameId"] - 1]
            scopes = []
            if frame.f_locals is not frame.f_globals:
                scopes.append(("Variables locales", visible(frame.f_locals), frame.f_locals.get("_algo_pending", ())))
            scopes.append(("Variables globales", visible(frame.f_globals), frame.f_globals.get("_algo_pending", ())))
            reply({"scopes": [{"name": name, "expensive": False, "variablesReference": self.store(data, pending)}
                              for name, data, pending in scopes if data]})
        elif cmd == "variables":
            reply(self.variables(args))
        elif cmd in ("continue", "stepIn", "stepOut", "next") and self.paused:
            self.action, self.depth, self.paused = cmd, len(self.frames), False
            self.frames.clear()
            self.refs.clear()
            reply({"allThreadsContinued": True} if cmd == "continue" else {})
            self.resume.set()
        elif cmd == "pause":
            self.pause_requested = True
            reply()
        elif cmd == "algoInput" and self.waiting:
            self.answer = str(args["value"])
            reply()
            self.input_ready.set()
        elif cmd in ("disconnect", "terminate"):
            self.cancelled = True
            reply()
            self.resume.set()
            self.input_ready.set()
            if cmd == "disconnect":
                return False
        elif cmd == "setExceptionBreakpoints":
            reply()
        else:
            self.response(request, error="Commande indisponible à cette étape.")
        return True

    def serve(self):
        stream = sys.stdin.buffer
        while True:
            size = 0
            while True:
                header = stream.readline()
                if not header:
                    return
                if not header.strip():
                    break
                if header.lower().startswith(b"content-length:"):
                    size = int(header.partition(b":")[2])
            if not 0 < size <= 8388608:
                return
            request = json.loads(stream.read(size))
            try:
                if not self.dispatch(request):
                    return
            except (OSError, SyntaxError, KeyError, IndexError, TypeError, ValueError) as exc:
                self.response(request, error=str(exc))


if __name__ == "__main__":
    Adapter().serve()
