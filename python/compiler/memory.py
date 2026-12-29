"""Bounded, structured rendering data for a paused algorithm."""
from itertools import islice


def visible(scope):
    return {k: v for k, v in scope.items() if not k.startswith("_") and not callable(v)}


def describe(value):
    if value is None:
        return "NIL"
    if isinstance(value, bool):
        return "Vrai" if value else "Faux"
    if isinstance(value, list):
        return f"[{len(value)} éléments]"
    if isinstance(value, dict):
        return "{" + ", ".join(islice(value, 5)) + "}"
    return str(value)[:256]


def build_memory(frame, stack):
    env = frame.f_globals
    entries = visible(env)
    if frame.f_locals is not env:
        entries.update(visible(frame.f_locals))
    pointer = env.get("Pointer")
    meta = env.get("_algo_vars_info", {})
    heap = env.get("_algo_heap", {})
    result = {"stack": stack, "grids": [], "arrows": [], "blocks": [], "chains": [], "files": []}

    def address(key):
        local_key = f"{frame.f_code.co_name}.{key}"
        addr = meta.get(local_key, meta.get(key, {})).get("addr")
        return f"@{addr}" if addr is not None else ""

    def link(name, value, origin=""):
        if not pointer or not isinstance(value, pointer):
            return
        target = str(value)
        result["arrows"].append({"name": name, "origin": origin, "target": target})
        # Follow actual heap references, never values parsed from console output.
        cursor = value
        nodes, seen = [], set()
        while len(nodes) < 32:
            addr = getattr(cursor, "_heap_addr", None)
            block = heap.get(addr)
            if not isinstance(block, dict):
                break
            if addr in seen:
                nodes.append({"addr": f"@{addr}", "value": "Cycle"})
                break
            seen.add(addr)
            keys = {key.lower(): key for key in block}
            field = next((keys[k] for k in ("suiv", "suivant", "next") if k in keys), None)
            if not field:
                break
            data = ", ".join(describe(v) for k, v in islice(block.items(), 8) if k != field)
            nodes.append({"addr": f"@{addr}", "value": data})
            cursor = block[field]
        if nodes:
            result["chains"].append({"name": name, "nodes": nodes, "tail": describe(cursor)})

    for name, value in islice(entries.items(), 64):
        if type(value).__name__ == "BinaryFile" and value.mode:
            result["files"].append({"name": name, "path": value.path.name, "mode": value.mode,
                                    "position": value.position(), "size": value.length(),
                                    "count": len(value.rows), "eof": value.eof(),
                                    "next": value.i + 1 if not value.eof() else None})
        elif isinstance(value, list):
            matrix = bool(value and isinstance(value[0], list))
            rows = value if matrix else [value]
            data = [[describe(x) for x in row[:16]] for row in rows[:12] if isinstance(row, list)]
            result["grids"].append({"name": name, "addr": address(name), "data": data,
                                    "rows": len(rows), "cols": len(rows[0])})
        elif isinstance(value, dict):
            for field, ptr in islice(value.items(), 16):
                link(f"{name}.{field}", ptr, address(name))
        else:
            link(name, value, address(name))

    for addr, block in islice(heap.items(), 64):
        items = block.items() if isinstance(block, dict) else enumerate(block if isinstance(block, list) else [block])
        result["blocks"].append({"addr": f"@{addr}",
                                 "fields": [[str(k), describe(v)] for k, v in islice(items, 12)]})
    return result
