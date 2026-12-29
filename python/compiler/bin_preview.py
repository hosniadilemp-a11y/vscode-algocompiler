"""Read-only, bounded inspection. Never invoke user algorithms to display data."""
import json
from pathlib import Path

from compiler.binary_files import Codec, LIMIT, FileError, parse_container, require


def inspect_binary(filename):
    path = Path(filename)
    require(path.suffix.lower() == ".bin" and path.is_file(), "Sélectionnez un fichier .bin.")
    require(path.stat().st_size <= LIMIT, "Fichier supérieur à 32 Mio.")
    with path.open("rb") as source:
        data = source.read(LIMIT + 1)
    require(len(data) <= LIMIT, "Fichier supérieur à 32 Mio.")
    schema, rows, offsets = parse_container(data)
    lines = [f"{path.name}  ·  AlgoCompiler ABIN 1", "",
             f"{len(rows)} valeur(s)   ·   {offsets[-1]} octets de données",
             "Les positions commencent à zéro et excluent les métadonnées.", "",
             "Position     Octets   Type                   Valeur", "─" * 72]
    for i, (tag, body) in enumerate(rows[:100]):
        require(len(tag) <= 65536, "Schéma trop long.")
        name, defs = json.loads(tag)
        require(isinstance(name, str) and isinstance(defs, dict) and len(defs) <= 256, "Schéma invalide.")
        codec = Codec({}, {k: dict(v) for k, v in defs.items()})
        require(codec.layout(name)[0] == tag, "Schéma invalide.")
        if b'POINTEUR_' in tag:
            text = "Graphe de pointeurs · ouvrir avec Lire pour restaurer les liens"
        elif len(body) > 8192:
            text = "Aperçu limité · " + body[:16].hex(" ") + " …"
        else:
            codec.env.update(Pointer=None, _algo_heap_next_addr=0)
            value = codec.decode(name, body)
            if name.startswith("TABLEAU_CHAINE_"):
                value = "".join(value[:value.index("#0")])
            text = json.dumps(value, ensure_ascii=False)
        lines.append(f"{offsets[i]:>8}   {len(body):>8}   {name[:20]:<20}   {text[:240]}")
    if len(rows) > 100:
        lines.append(f"… {len(rows) - 100} autre(s) valeur(s)")
    return "\n".join(lines)

