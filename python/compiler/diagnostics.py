"""Presentation of diagnostics for the CLI and editor. Positions are one-based."""
import re

from compiler.debugger import format_declared_type

_LABELS = {
    "Syntax Error": "Syntaxe", "Lexical Error": "Caractère invalide",
    "Semantic Error": "Sémantique", "Critical Error": "Compilation",
}


def _missing_semicolon(source, errors, compile_again):
    """Only offer an edit if adding exactly one semicolon fixes the program."""
    if not errors or any(e.get("type") != "Syntax Error" for e in errors):
        return None
    lines = source.split("\n")
    index = int(errors[0].get("line") or 0) - 2
    if not 0 <= index < len(lines):
        return None
    while index >= 0:
        # Quoted comment delimiters and the special null character #0 are data.
        prefix = re.match(r'''(?:[^"'/#]|"[^"]*"|'[^']*'|/(?!/)|#\d)*''', lines[index])[0].rstrip()
        if prefix:
            break
        index -= 1
    if index < 0 or prefix.endswith((";", ".")):
        return None
    lines[index] = prefix + ";" + lines[index][len(prefix):]
    code, remaining = compile_again("\n".join(lines))
    if not code or remaining:
        return None
    return {"line": index + 1, "column": len(prefix) + 1, "code": "E2.semicolon",
            "type": "Syntaxe", "message": "Il manque un point-virgule (;) à la fin de cette instruction."}


def explain(source, raw_errors, compile_again):
    if not raw_errors:
        return []
    fix = _missing_semicolon(source, raw_errors, compile_again)
    if fix:
        return [fix]
    result, seen = [], set()
    for error in raw_errors:
        line = error.get("line") or max(1, len(source.rstrip().splitlines()))
        column = error.get("column") or 0
        kind = error.get("type", "Erreur")
        message = error.get("message", "Erreur de compilation")
        key = (line, column, kind, "" if kind == "Syntax Error" else message)
        if key in seen:
            continue
        seen.add(key)
        mismatch = re.fullmatch(r"Type mismatch: Cannot assign (.+) to (.+) \((.+)\)", message)
        if mismatch:
            got, name, expected = mismatch.groups()
            message = f"« {name} » attend le type {format_declared_type(expected)}. Type reçu : {format_declared_type(got)}."
        elif message.startswith("Syntax error at '"):
            message = f"Élément inattendu {message[16:]}. Vérifiez aussi l’instruction précédente."
        elif message == "Syntax error at EOF":
            message = "Fin du fichier inattendue. Vérifiez la fermeture des blocs et le point après Fin."
        elif message.startswith("Illegal character "):
            message = "Caractère non reconnu " + message[18:] + "."
        elif message.startswith("Expected 'a' in Pour"):
            message = "Séparez les deux bornes avec « a », par exemple Pour i := 0 a n-1 Faire."
        elif message.startswith("Missing semicolon"):
            message = "Vérifiez la déclaration et son point-virgule final."
        elif message == "Syntax error in statement":
            message = "Vérifiez la syntaxe de cette instruction."
        elif message.startswith("Type error: Array element"):
            message = "Un élément de chaîne attend un caractère entre apostrophes."
        result.append({"line": line, "column": column, "code": error.get("error_code"),
                       "type": _LABELS.get(kind, kind), "message": message})
    return result
