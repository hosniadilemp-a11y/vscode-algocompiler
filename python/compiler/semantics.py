"""Checks shared between declaration, expression and statement productions.

Store source positions, never PLY production objects. Subprograms may occur
before the main declarations, so unresolved names are checked after parsing.
"""
from difflib import get_close_matches
import ast
import keyword

from compiler.debugger import format_declared_type

BUILTINS = {
    "abs": ("_algo_abs", 1, 1), "sqrt": ("_algo_sqrt", 1, 1),
    "puissance": ("_algo_puissance", 2, 2), "souschaine": ("_algo_sous_chaine", 2, 3),
    "min": ("_algo_min", 1, None), "max": ("_algo_max", 1, None),
}


def site(p, index=1):
    pos = p.lexpos(index)
    return p.lineno(index), pos - p.lexer.lexdata.rfind("\n", 0, pos)


def suggestion(name, choices):
    matches = get_close_matches(name, sorted(choices), n=1, cutoff=.68)
    return f" Vouliez-vous écrire « {matches[0]} » ?" if matches else ""


def slot(code):
    """Recognize an indexed lvalue, including a field or a matrix cell."""
    if not code.endswith("]"):
        return None
    try:
        node = ast.parse(code, mode="eval").body
    except SyntaxError:
        return None
    if not isinstance(node, ast.Subscript):
        return None
    root = node
    while isinstance(root, ast.Subscript):
        root = root.value
    if not isinstance(root, ast.Name):
        return None
    key = node.slice
    if isinstance(key, getattr(ast, "Index", ())):  # Python 3.8
        key = key.value
    return root.id, ast.get_source_segment(code, node.value), ast.get_source_segment(code, key)


class Checks:
    def __init__(self, prototypes=None):
        self.prototypes = prototypes or {}
        self.forwards = set()
        self.errors = []
        self.uses = []
        self.types = []
        self.calls = []
        self.signatures = {}
        self.returns = {}
        self.modes = set()
        self.uninitialized = {}
        self.addressed = {}

    def error(self, where, code, message):
        self.errors.append(dict(line=where[0], column=where[1], type="Semantic Error",
                                error_code=code, message=message))

    def declare(self, p, idx, name, table):
        if name in table:
            self.error(site(p, idx), "E3.doublon", f"« {name} » est déjà déclaré dans cette portée.")
        if keyword.iskeyword(name) or name.startswith(("_algo_", "_b_", "_ref_", "_tmp_")) or name in ("Pointer", "__builtins__"):
            self.error(site(p, idx), "E3.nom", f"Le nom « {name} » est réservé. Choisissez un autre nom.")

    def use(self, p, scope, idx=1, write=False):
        self.uses.append((site(p, idx), scope, p[idx], write))

    def procedure(self, p, name, params, references, result, compatible):
        self.signatures[name] = (params, set(references), result)
        if result is not None:
            returns = self.returns.get(name, [])
            if not returns:
                self.error(site(p), "E5.retour", f"Ajoutez Retourner dans la fonction « {name} ».")
            for where, actual in returns:
                if not compatible(result, actual):
                    self.error(where, "E5.type", f"« {name} » doit retourner {format_declared_type(result)}"
                               f" au lieu de {format_declared_type(actual)}.")

    def finish(self, symbols, records, constants, compatible):
        for where, scope, name, write in self.uses:
            local = symbols.get(scope, {})
            if name not in local and name not in symbols["global"]:
                if where not in self.modes:
                    hint = suggestion(name, set(local) | set(symbols["global"]))
                    self.error(where, "E3.1", f"Variable « {name} » non déclarée.{hint}")
            elif write and name in constants and (scope == "global" or name not in local):
                self.error(where, "E3.constante", f"Impossible de modifier la constante « {name} ».")
        for where, name in self.types:
            if name not in records:
                self.error(where, "E3.type", f"Type « {name} » inconnu." + suggestion(name, records))
        for where, scope, name, args, types in self.calls:
            if name in self.signatures:
                params, refs, _ = self.signatures[name]
                if len(args) != len(params):
                    self.arity(where, name, len(params), len(args))
                    continue
                for i, ((param, expected), arg, actual) in enumerate(zip(params, args, types)):
                    by_ref = i in refs
                    constant = arg in constants and (scope == "global" or arg not in symbols.get(scope, {}))
                    # Records selected from an array and explicit pointer addresses
                    # are mutable references in the course's calling convention.
                    address = expected.startswith("POINTEUR_") and arg.startswith("Pointer(")
                    cell = slot(arg) if by_ref else None
                    if cell and cell[0] in constants and (scope == "global" or cell[0] not in symbols.get(scope, {})):
                        constant = True
                    variable = arg.isidentifier() and arg not in ("True", "False", "None")
                    if by_ref and (constant or not (variable or address or cell)):
                        self.error(where, "E5.var", f"« {name} » attend une variable modifiable pour Var {param}.")
                    elif (expected.startswith("TABLEAU_") and actual.startswith("TABLEAU_")
                          and expected.rsplit("_", 1)[0].upper() == actual.rsplit("_", 1)[0].upper()):
                        # A parameter may describe a buffer with a different capacity.
                        # Bounds are checked against the actual array on each access.
                        continue
                    elif not compatible(expected, actual) or (by_ref and not compatible(actual, expected)):
                        self.error(where, "E5.argument", f"Argument {i+1} de « {name} » ({param})"
                                   f" attendu en {format_declared_type(expected)}, reçu en {format_declared_type(actual)}.")
            elif name.lower() in BUILTINS:
                _, lo, hi = BUILTINS[name.lower()]
                if len(args) < lo or (hi is not None and len(args) > hi):
                    count = lo if lo == hi else (f"{lo} à {hi}" if hi else f"au moins {lo}")
                    self.arity(where, name, count, len(args))
                elif name.lower() in ("min", "max") and len(args) == 1 and not types[0].startswith("TABLEAU_"):
                    self.error(where, "E5.argument", f"« {name} » attend un tableau ou plusieurs valeurs.")
            else:
                hint = suggestion(name, self.signatures)
                self.error(where, "E5.inconnu", f"Fonction ou procédure « {name} » inconnue.{hint}")
        return sorted(self.errors, key=lambda error: (error["line"], error["column"]))

    def arity(self, where, name, expected, actual):
        self.error(where, "E5.nombre", f"« {name} » attend {expected} argument(s). Vous en avez fourni {actual}.")
