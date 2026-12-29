"""ABIN v1. The compiler also embeds this module in exported Python programs."""
from bisect import bisect_left
from contextlib import contextmanager
import json
import os
from pathlib import Path
import struct
import tempfile
import unicodedata

MAGIC = b"ABIN\x01"
LIMIT = 32 * 1024 * 1024
MAX_COUNT = 500000
WIDTH = {"ENTIER": 4, "REEL": 8, "BOOLEEN": 1, "CARACTERE": 4}


class FileError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise FileError(message)


def canonical(t):
    u = t.upper()
    if u.endswith("_TYPE"):
        u = u[:-5]
    if u in WIDTH or u == "CHAINE":
        return u
    if t.startswith("POINTEUR_"):
        return "POINTEUR_" + canonical(t[9:])
    for prefix, dims in (("TABLEAU_", 1), ("MATRICE_", 2)):
        if t.startswith(prefix):
            parts = t[len(prefix):].rsplit("_", dims)
            require(len(parts) == dims + 1 and all(s.isdigit() for s in parts[1:]),
                    "Dimensions manquantes pour le tableau.")
            return prefix + "_".join([canonical(parts[0])] + parts[1:])
    return t


def shape(t):
    if t.startswith("MATRICE_"):
        elem, rows, cols = t[8:].rsplit("_", 2)
        n, base = int(rows), "TABLEAU_" + elem + "_" + cols
    else:
        elem, size = t[8:].rsplit("_", 1)
        n, base = int(size), elem
    require(0 < n <= MAX_COUNT, "Dimension invalide ou trop grande.")
    return n, base


def u32(n):
    return struct.pack("<I", n)


def frame(data):
    return u32(len(data)) + data


class Reader:
    def __init__(self, data):
        self.data = data
        self.i = 0

    def take(self, n):
        end = self.i + n
        require(0 <= n and end <= len(self.data), "Fichier tronqué ou longueur invalide.")
        data = self.data[self.i:end]
        self.i = end
        return data

    def number(self):
        return int.from_bytes(self.take(4), "little")

    def block(self):
        return self.take(self.number())


class Codec:
    """Schemas include only the declarations reachable from the saved type."""
    def __init__(self, env, records):
        self.env = env
        self.records = {k: [(name, canonical(t)) for name, t in fields.items()]
                        for k, fields in records.items()}
        self.cache = {}

    def layout(self, t):
        if t in self.cache:
            return self.cache[t]
        defs = {}
        pending = [t]
        while pending:
            a = pending.pop()
            if a.startswith("POINTEUR_"):
                pending.append(a[9:])
            elif a.startswith(("TABLEAU_", "MATRICE_")):
                pending.append(shape(a)[1])
            elif a not in WIDTH and a != "CHAINE" and a not in defs:
                require(a in self.records, "Type de fichier inconnu ou non sérialisable : " + a)
                defs[a] = self.records[a]
                pending.extend(b for _, b in defs[a])

        sizes = {}
        def size(a, seen):
            if a in sizes:
                return sizes[a]
            if a in WIDTH:
                return WIDTH[a]
            if a == "CHAINE" or a.startswith("POINTEUR_"):
                return None
            if a.startswith(("TABLEAU_", "MATRICE_")):
                n, base = shape(a)
                w = 4 if base == "CHAINE" else size(base, seen)
                return None if w is None else n * w
            require(a not in seen, "Enregistrement récursif sans pointeur.")
            widths = [size(b, seen | {a}) for _, b in defs[a]]
            sizes[a] = None if None in widths else sum(widths)
            return sizes[a]

        width = size(t, set())
        require(width is None or 0 < width <= LIMIT, "Taille de valeur invalide.")
        schema = json.dumps([t, defs], sort_keys=True, separators=(",", ":")).encode("utf8")
        require(len(schema) <= 65536, "Schéma trop long.")
        self.cache[t] = (schema, width)
        return schema, width

    def fixed(self, t):
        width = self.layout(canonical(t))[1]
        require(width is not None, "Taille variable. Utilisez Taille(variable) ou mémorisez Position(f).")
        return width

    def measure(self, t, x):
        t = canonical(t)
        return self.layout(t)[1] or len(self.encode(t, x))

    def encode(self, t, value):
        P = self.env["Pointer"]
        data, blocks, ids = bytearray(), [], {}

        budget = MAX_COUNT

        def put(a, x):
            nonlocal budget
            budget -= 1
            require(budget >= 0, "Trop d’éléments dans une valeur.")
            require(len(data) <= LIMIT, "Valeur trop volumineuse.")
            if a.startswith("POINTEUR_"):
                if x is None or (isinstance(x, P) and x.var_name is None and x.base_var is None and x._heap_addr is None):
                    data.extend(bytes(8))
                    return
                require(isinstance(x, P), "Pointeur invalide.")
                require(x._heap_addr is None or x._heap_addr in self.env["_algo_heap"],
                        "Pointeur libéré.")
                target = x._get_target_container()
                require(target is not x, "Pointeur non initialisé.")
                key = id(target) if isinstance(target, (dict, list)) else (id(x.namespace), x.var_name)
                values = target if isinstance(target, list) else [target]
                require(0 <= x.index < len(values) <= MAX_COUNT, "Indice de pointeur invalide.")
                if key not in ids:
                    blocks.append((a[9:], values))
                    ids[key] = len(blocks)
                idx = ids[key]
                require(blocks[idx - 1][0] == a[9:], "Types de pointeurs incompatibles.")
                data.extend(u32(idx) + u32(x.index))
                return
            require(x is not None, "Valeur non initialisée de type " + a + ".")
            if a == "ENTIER":
                require(type(x) is int and -2147483648 <= x < 2147483648, "Entier hors limites (32 bits).")
                data.extend(struct.pack("<i", x))
            elif a == "REEL":
                require(type(x) in (int, float), "Réel attendu.")
                data.extend(struct.pack("<d", x))
            elif a == "BOOLEEN":
                require(type(x) is bool, "Booléen attendu.")
                data.append(int(x))
            elif a == "CARACTERE":
                if x in ("#0", "\0"):
                    data.extend(bytes(4))
                else:
                    require(isinstance(x, str) and len(x) == 1, "Un caractère est attendu.")
                    data.extend(x.encode("utf-32-le"))
            elif a == "CHAINE" or a.startswith("TABLEAU_CHAINE_"):
                require(isinstance(x, (list, str)), "Chaîne attendue.")
                text = self.env["_algo_to_string"](x)
                if a == "CHAINE":
                    data.extend(frame(text.encode("utf8")))
                else:
                    n, _ = shape(a)
                    require(len(text) < n and "\0" not in text, "Chaîne trop longue ou caractère nul interne.")
                    data.extend(text.encode("utf-32-le") + bytes(4 * (n - len(text))))
            elif a.startswith(("TABLEAU_", "MATRICE_")):
                n, base = shape(a)
                require(isinstance(x, list) and len(x) == n, "Dimensions incompatibles.")
                for item in x:
                    put(base, item)
            else:
                require(isinstance(x, dict) and a in self.records, "Enregistrement attendu.")
                for name, base in self.records[a]:
                    try:
                        put(base, x.get(name))
                    except FileError as error:
                        raise FileError(f"Champ {name} : {error}") from error

        try:
            put(t, value)
            # Appending during traversal visits each reachable block exactly once.
            for base, values in blocks:
                data.extend(u32(len(values)))
                for item in values:
                    put(base, item)
        except (OverflowError, UnicodeError, struct.error) as error:
            raise FileError("Valeur non représentable dans le fichier.") from error
        require(0 < len(data) <= LIMIT, "Valeur trop volumineuse.")
        return bytes(data)

    def decode(self, t, payload):
        reader = Reader(payload)
        P = self.env["Pointer"]
        pending, links, blocks = [], [], []
        budget = MAX_COUNT

        def get(a):
            nonlocal budget
            budget -= 1
            require(budget >= 0, "Trop d’éléments dans une valeur.")
            if a.startswith("POINTEUR_"):
                idx, offset = reader.number(), reader.number()
                ref = P()
                if not idx:
                    require(offset == 0, "Référence NIL incorrecte.")
                    return ref
                require(idx <= len(pending) + 1, "Référence de pointeur inconnue.")
                if idx > len(pending):
                    pending.append(a[9:])
                require(pending[idx - 1] == a[9:], "Référence de type incompatible.")
                links.append((ref, idx - 1, offset))
                return ref
            if a == "ENTIER":
                return struct.unpack("<i", reader.take(4))[0]
            if a == "REEL":
                return struct.unpack("<d", reader.take(8))[0]
            if a == "BOOLEEN":
                v = reader.take(1)[0]
                require(v < 2, "Booléen invalide.")
                return bool(v)
            if a == "CARACTERE":
                ch = reader.take(4).decode("utf-32-le")
                return "#0" if ch == "\0" else ch
            if a == "CHAINE":
                return reader.block().decode("utf8")
            if a.startswith("TABLEAU_CHAINE_"):
                n, _ = shape(a)
                text = reader.take(4 * n).decode("utf-32-le")
                first, zero, rest = text.partition("\0")
                require(zero and not rest.strip("\0"), "Terminaison de chaîne incorrecte.")
                return list(first) + ["#0"] + [None] * len(rest)
            if a.startswith(("TABLEAU_", "MATRICE_")):
                n, base = shape(a)
                return [get(base) for _ in range(n)]
            return {name: get(base) for name, base in self.records[a]}

        try:
            result = get(t)
            for base in pending:
                n = reader.number()
                require(0 < n <= budget, "Bloc de pointeur invalide.")
                blocks.append([get(base) for _ in range(n)])
        except UnicodeError as error:
            raise FileError("Encodage invalide dans le fichier.") from error
        require(reader.i == len(payload), "Taille de valeur incorrecte.")
        # Validate the entire graph before adding any objects to the Algo heap.
        for _, idx, offset in links:
            require(offset < len(blocks[idx]), "Décalage de pointeur invalide.")
        addr = self.env["_algo_heap_next_addr"]
        allocated = {}
        for ref, idx, offset in links:
            if idx not in allocated:
                block = blocks[idx]
                if len(block) == 1 and isinstance(block[0], dict):
                    block = block[0]
                allocated[idx] = (addr, block)
                self.env["_algo_heap"][addr] = block
                addr += len(blocks[idx]) * (self.layout(pending[idx])[1] or 1)
            ref._heap_addr, ref.base_var = allocated[idx]
            ref.index = offset
        self.env["_algo_heap_next_addr"] = addr
        return result


def parse_container(data, expected=None, width=None):
    """Read bounded rows. No disk-provided schema is ever used to execute code."""
    reader = Reader(data)
    require(reader.take(len(MAGIC)) == MAGIC, "Format inconnu. Ce fichier n’est pas un ABIN v1.")
    schema = reader.block()
    require(expected is None or schema == expected, "Type ou structure du fichier incompatible.")
    if expected is None and schema:
        # Only used for read-only inspection of files outside the compiler.
        try:
            require(len(schema) <= 65536, "Schéma trop long.")
            t, defs = json.loads(schema)
            if not isinstance(t, str) or not isinstance(defs, dict) or len(defs) > 256:
                raise ValueError()
            codec = Codec({}, {k: dict(v) for k, v in defs.items()})
            check, width = codec.layout(t)
            require(schema == check, "Schéma invalide.")
        except (AttributeError, ValueError, TypeError, RecursionError, KeyError, IndexError) as error:
            raise FileError("Schéma invalide.") from error
    rows, offsets = [], [0]
    while reader.i < len(data):
        require(len(rows) < MAX_COUNT, "Trop de valeurs dans le fichier.")
        tag = schema or reader.block()
        body = reader.take(width) if width else reader.block()
        require(tag and body, "Type ou valeur vide dans le fichier.")
        rows.append((tag, body))
        offsets.append(offsets[-1] + len(body))
    return schema, rows, offsets


def stamp(path):
    try:
        s = path.stat()
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns
    except FileNotFoundError:
        return None


class BinaryFile:
    def __init__(self, owner, t):
        self.owner = owner
        self.codec = owner.codec
        self.t = canonical(t) if t else ""
        self.schema, self.width = self.codec.layout(self.t) if t else (b"", None)
        self.path = self.mode = None
        self.rows, self.offsets = [], [0]
        self.i = 0

    def __str__(self):
        if not self.mode:
            return "Fermé"
        return f"{self.path.name} · {self.mode} · {self.position()}/{self.length()} octets"

    def check(self, *allowed):
        require(self.mode, "Fichier fermé. Utilisez Ouvrir avant cette opération.")
        require(not allowed or self.mode in allowed, f"Opération interdite en mode {self.mode}.")

    def open(self, name, mode):
        require(not self.mode, "Ce fichier est déjà ouvert.")
        name = self.codec.env["_algo_to_string"](name)
        mode = unicodedata.normalize("NFKD", self.codec.env["_algo_to_string"](mode))
        key = "".join(c for c in mode.lower() if not unicodedata.combining(c) and c not in " _-")
        mode = {"lecture": "Lecture", "ecriture": "Ecriture", "miseajour": "MiseAJour",
                "ajout": "Ajout"}.get(key)
        require(mode, "Mode attendu : Lecture, Ecriture, MiseAJour ou Ajout.")
        root = Path.cwd().resolve()
        require("\0" not in name, "Nom de fichier invalide.")
        path = Path(name)
        require(path.suffix.lower() == ".bin" and not path.is_absolute() and not path.drive
                and ".." not in path.parts and "\0" not in name and ":" not in name,
                "Utilisez un chemin .bin relatif au dossier du programme.")
        require(not path.is_symlink(), "Lien symbolique interdit.")
        path = path.resolve()
        require(root in path.parents and path.parent.is_dir(), "Dossier de fichier invalide.")
        require(path not in self.owner.active, "Ce fichier est déjà ouvert.")
        original = stamp(path)
        rows, offsets = [], [0]
        if original is None:
            require(mode in ("Ecriture", "Ajout"), f"Fichier introuvable : {name}.")
        else:
            require(path.is_file() and original[2] <= LIMIT, "Fichier invalide ou supérieur à 32 Mio.")
            with path.open("rb") as stream:
                data = stream.read(LIMIT + 1)
            require(len(data) <= LIMIT, "Fichier supérieur à 32 Mio.")
            if mode == "Ecriture":
                require(not data or data.startswith(MAGIC), "Refus de remplacer un fichier étranger.")
            elif data:
                _, rows, offsets = parse_container(data, self.schema, self.width)
        self.path, self.mode, self.original = path, mode, original
        self.rows, self.offsets = rows, offsets
        self.i = len(rows) if mode == "Ajout" else 0
        self.dirty = original is None or mode == "Ecriture"
        self.byte_count = len(MAGIC) + 4 + len(self.schema) + sum(self.cost(*row) for row in rows)
        self.owner.active[path] = self

    def cost(self, tag, payload):
        return len(payload) + (0 if self.width else 4) + (0 if self.schema else len(tag) + 4)

    def position(self):
        self.check()
        return self.offsets[self.i]

    def length(self):
        self.check()
        return self.offsets[-1]

    def eof(self):
        self.check()
        return self.i == len(self.rows)

    def move(self, delta):
        self.check("Lecture", "MiseAJour")
        require(type(delta) is int, "Pointer attend un déplacement entier en octets.")
        pos = self.position() + delta
        i = bisect_left(self.offsets, pos)
        require(i < len(self.offsets) and self.offsets[i] == pos,
                f"Pointer : l’octet {pos} ne correspond pas à une limite de valeur.")
        self.i = i

    def resolve(self, raw, reading=False):
        t = canonical(raw)
        if self.t:
            if t == "POINTEUR" and self.t.startswith("POINTEUR_"):
                return self.t
            if not reading and t == "ENTIER" and self.t == "REEL":
                return "REEL"
            require(t == self.t or (self.t == "CHAINE" and t.startswith("TABLEAU_CHAINE_"))
                    or (t == "CHAINE" and self.t.startswith("TABLEAU_CHAINE_")),
                    f"Type incompatible. Le fichier attend {self.t}, valeur de type {t}.")
            return self.t
        return t

    def write(self, raw, value):
        self.check("Ecriture", "Ajout", "MiseAJour")
        replacing = self.mode == "MiseAJour"
        if replacing:
            require(not self.eof(), "Fin du fichier. Utilisez Ajout pour écrire une nouvelle valeur.")
        else:
            require(len(self.rows) < MAX_COUNT, "Trop de valeurs dans le fichier.")
        t = self.resolve(raw)
        tag, _ = self.codec.layout(t)
        payload = self.codec.encode(t, value)
        old_cost = self.cost(*self.rows[self.i]) if replacing else 0
        new_size = self.byte_count - old_cost + self.cost(tag, payload)
        require(new_size <= LIMIT, "Fichier supérieur à 32 Mio.")
        if replacing:
            old_tag, old = self.rows[self.i]
            require(tag == old_tag, "Type incompatible avec la valeur à remplacer.")
            self.rows[self.i] = tag, payload
            delta = len(payload) - len(old)
            if delta:
                for k in range(self.i + 1, len(self.offsets)):
                    self.offsets[k] += delta
        else:
            self.rows.append((tag, payload))
            self.offsets.append(self.offsets[-1] + len(payload))
        self.i += 1
        self.byte_count, self.dirty = new_size, True

    @contextmanager
    def read(self, raw):
        self.check("Lecture", "MiseAJour")
        require(not self.eof(), f"Fin du fichier {self.path.name} à l’octet {self.position()}.")
        tag, payload = self.rows[self.i]
        t = self.resolve(raw, reading=True)
        require(tag == self.codec.layout(t)[0],
                f"Type incompatible à l’octet {self.position()}.")
        value = self.codec.decode(t, payload)
        if t == "CHAINE" and canonical(raw).startswith("TABLEAU_CHAINE_"):
            n, _ = shape(canonical(raw))
            require(len(value) < n, "Chaîne trop longue pour la destination.")
            value = list(value) + ["#0"] + [None] * (n - len(value) - 1)
        yield value
        self.i += 1

    def close(self, commit=True):
        self.check()
        if commit and self.dirty:
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as out:
                    temporary = Path(out.name)
                    out.write(MAGIC + frame(self.schema))
                    for tag, payload in self.rows:
                        if not self.schema:
                            out.write(frame(tag))
                        out.write(payload if self.width else frame(payload))
                    out.flush()
                    os.fsync(out.fileno())
                require(stamp(self.path) == self.original and not self.path.is_symlink(),
                        "Le fichier a changé pendant son utilisation. Enregistrement annulé.")
                os.replace(temporary, self.path)
                temporary = None
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        self.owner.active.pop(self.path)
        self.mode = None
        self.rows, self.offsets = [], [0]


class FileRuntime:
    def __init__(self, env, records):
        self.active = {}
        self.codec = Codec(env, records)

    def handle(self, t):
        return BinaryFile(self, t)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        for handle in list(self.active.values()):
            handle.close(commit=exc_type is None)

