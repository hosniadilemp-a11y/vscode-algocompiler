import ply.yacc as yacc
from compiler.lexer import tokens
from compiler.semantics import BUILTINS, Checks, site, slot

checks = Checks()

# Global registry for record (Enregistrement) type definitions
# { 'TypeName': { 'field_name': 'FieldType', ... } }  (ordered dict preserves field order)
record_types = {}
constants = set()


def file_error(p, message):
    parser_errors.append({"line": p.lineno(1), "column": 1, "message": message,
                          "type": "Semantic Error", "error_code": "E3.fichier"})


def io_type(code, declared):
    # String variables lose their capacity in normal string expressions.
    if declared.upper() in ("CHAINE", "CHAINE_TYPE") and code.isidentifier():
        _, key = find_variable(code)
        info = mem_alloc.vars_info.get(key, {})
        if info and key not in constants:
            return "TABLEAU_CHAINE_" + str(info["size"] // info["element_size"])
    return declared


def check_transfer(p, handle, t, reading=False):
    from compiler.binary_files import canonical, FileError
    try:
        target = canonical(handle[8:])
        actual = canonical(t)
        if actual in ("UNKNOWN", "") or actual.startswith("FICHIER:"):
            file_error(p, "Une variable de données déclarée est attendue.")
        elif target and actual != target:
            if (not reading and ((actual == "ENTIER" and target == "REEL") or
                (actual == "POINTEUR" and target.startswith("POINTEUR_")))):
                return
            if ((actual == "CHAINE" and target.startswith("TABLEAU_CHAINE_")) or
                (target == "CHAINE" and actual.startswith("TABLEAU_CHAINE_"))):
                return
            file_error(p, f"Type incompatible avec le fichier. Type attendu : {target}, type reçu : {actual}.")
    except FileError as error:
        file_error(p, str(error))


# Indentation management
indent_level = 0
base_function_indent = ""

def get_indent():
    # Inside a function, we might need a base indent plus the current level
    return base_function_indent + "    " * indent_level

def increase_indent():
    global indent_level
    indent_level += 1

def decrease_indent():
    global indent_level
    indent_level -= 1

# Symbol Table with scoping
# symbol_table = { 'global': {}, 'func_name': {} }
symbol_table = {'global': {}}
scope_stack = ['global']
function_return_types = {}
subprogram_var_param_indices = {}
globals_modified_in_subprogram = {}
current_subprogram_var_params = set()

def push_scope(name):
    scope_stack.append(name)
    if name not in symbol_table:
        symbol_table[name] = {}

def pop_scope():
    if len(scope_stack) > 1:
        scope_stack.pop()

def get_current_scope():
    return symbol_table[scope_stack[-1]]

def add_variable(p, name, type_name):
    checks.declare(p, 2 if p.slice[1].type == "VAR" else 1, name, get_current_scope())
    get_current_scope()[name] = type_name
    if p.slice[0].type == "var_list" and not type_name.startswith(("FICHIER:", "POINTEUR", "^")):
        checks.uninitialized.setdefault(scope_stack[-1], []).append(name)


def aggregate(t):
    return t in record_types or t.upper() == "CHAINE" or t.startswith(("TABLEAU_", "MATRICE_"))


def owner_for(name):
    if name in current_subprogram_var_params and aggregate(get_current_scope().get(name, "")):
        return f"_algo_owner_{name}"
    pending = "_algo_global_pending" if is_local_scope() and name not in get_current_scope() else "_algo_pending"
    return f"({pending}, {name!r})"


def mark_written(target):
    """Clear the original variable's flag on a successful write, including through Var."""
    name = target.split("[", 1)[0]
    if not name.isidentifier():
        return ""
    if name in current_subprogram_var_params:
        if aggregate(get_current_scope().get(name, "")):
            return f"; _algo_owner_{name}[0].discard(_algo_owner_{name}[1])"
        return ""  # Pointer._set handles scalar references.
    pending = "_algo_global_pending" if is_local_scope() and name not in get_current_scope() else "_algo_pending"
    return f"; {pending}.discard({name!r})"


def address_of(name):
    data_type, key = find_variable(name)
    if scalar_reference(name, data_type):
        return name
    local = is_local_scope() and name in get_current_scope()
    if local and data_type.upper() in ("ENTIER", "REEL", "BOOLEEN", "CARACTERE"):
        checks.addressed.setdefault(scope_stack[-1], set()).add(name)
    namespace = "locals()" if local else "globals()"
    return f"Pointer({name!r}, {namespace}, alloc_name={key!r})"


def local_accessors(scope):
    # Python locals() can be a snapshot. Use closures for mutable local scalars.
    names = sorted(checks.addressed.get(scope, ()))
    if not names:
        return ""
    code = "    _algo_cells = {}\n"
    for name in names:
        code += (f"    def _algo_set_{name}(_algo_value):\n"
                 f"        nonlocal {name}\n"
                 f"        {name} = _algo_value\n"
                 f"    _algo_cells[{name!r}] = (lambda: {name}, _algo_set_{name})\n")
    return code


def is_local_scope():
    return len(scope_stack) > 1

def find_variable(name):
    """Search for variable in scope stack (local then global)."""
    for scope in reversed(scope_stack):
        if name in symbol_table.get(scope, {}):
            var_type = symbol_table[scope][name]
            alloc_name = f"{scope}.{name}" if scope != 'global' else name
            return var_type, alloc_name
    return 'UNKNOWN', name

def _extract_array_element_type(var_type):
    if not var_type.startswith('TABLEAU_'):
        return var_type
    parts = var_type.split('_')
    if len(parts) > 1 and parts[-1].isdigit():
        return '_'.join(parts[1:-1])
    return var_type.replace('TABLEAU_', '', 1)

current_subprogram_type = None # 'function' or 'procedure'

def get_default_value(type_name):
    if type_name.startswith("FICHIER:"):
        return f"_algo_files.handle({type_name[8:]!r})"
    t = type_name.lower()
    if t in ('entier', 'reel', 'booleen', 'caractere', 'chaine'):
        return f"_algo_unset({t!r})"
    if t.startswith(('pointeur_', '^')): return 'None'
    if t.startswith('tableau_chaine_'):
        return f"_algo_unset_string({int(t.split('_')[-1])})"

    if t.startswith('matrice_'):
        parts = type_name.split('_')
        try:
            # Format: MATRICE_TYPE_ROWS_COLS
            rows = int(parts[-2])
            cols = int(parts[-1])
            elem_type = '_'.join(parts[1:-2])
            if elem_type.upper() == "CHAINE":
                return f"[_algo_unset_string({cols}) for _ in _b_range({rows})]"
            elem_default = get_default_value(elem_type)
            return f"[[{elem_default} for _ in _b_range({cols})] for _ in _b_range({rows})]"
        except:
            pass

    if t.startswith('tableau_'):
        parts = type_name.split('_')
        try:
            size = int(parts[-1])
            elem_type = '_'.join(parts[1:-1])
            elem_default = get_default_value(elem_type)
            return f"[{elem_default} for _ in _b_range({size})]"
        except:
            return '[]'

    # Each record gets its own fields and nested arrays.
    if type_name in record_types:
        return _build_record_init(type_name)
    return '{}'

def _build_record_init(type_name):
    """Build the Python dict literal that represents a fresh record of the given type."""
    fields = record_types.get(type_name, {})
    items = []
    for fname, ftype in fields.items():
        default = get_default_value(ftype)
        items.append(f"'{fname}': {default}")
    return '{' + ', '.join(items) + '}'

def check_type_compatibility(var_type, expr_type):
    if var_type == 'UNKNOWN' or expr_type == 'UNKNOWN':
        return True # Be lenient with unknown types
    
    # Normalize to lowercase for comparison
    v_type = var_type.lower()
    e_type = expr_type.lower()
    
    # Allow NIL (POINTEUR) or ALLOUER_CALL to be assigned to any pointer type
    if v_type.startswith('pointeur_') and (e_type == 'pointeur' or e_type == 'allouer_call'):
        return True
    
    # Exact match (case-insensitive)
    if v_type == e_type:
        return True
    
    # Handle _TYPE suffix variations
    v_base = v_type.replace('_type', '')
    e_base = e_type.replace('_type', '')
    if v_base == e_base:
        return True
    
    # Allow numeric promotions (Entier -> Reel)
    if v_base in ['reel'] and e_base in ['entier']:
        return True
    
    # Allow types with internal structure if base matches
    if v_type.startswith('tableau_') and e_type.startswith('tableau_'):
         # Allow different sizes for fixed strings
         if v_type.startswith('tableau_chaine_') and e_type.startswith('tableau_chaine_'):
             return True
         return v_type == e_type

    # Allow Chaine <-> TABLEAU_CHAINE_N interchange (fixed strings)
    if (v_type == 'chaine' and e_type.startswith('tableau_chaine_')) or (
        e_type == 'chaine' and v_type.startswith('tableau_chaine_')
    ):
        return True
    
    if v_type.startswith('matrice_') and e_type.startswith('matrice_'):
         return v_type == e_type
    
    # Allow array to pointer decay (e.g., ptr := t where t is an array)
    if v_type.startswith('pointeur_') and e_type.startswith('tableau_'):
        v_base = v_type.replace('pointeur_', '').replace('_type', '')
        e_base = _extract_array_element_type(expr_type).lower().replace('_type', '')
        if v_base == e_base:
            return True

    # Allow Chaine to decay to pointer (it's an array of characters)
    if v_type.startswith('pointeur_') and e_type == 'chaine':
        v_base = v_type.replace('pointeur_', '').replace('_type', '')
        if v_base in ['chaine', 'caractere']:
            return True
            
    return False

# Precedence rules
precedence = (
    ('left', 'OR'),
    ('left', 'AND'),
    ('right', 'NOT'),
    ('left', 'EQUALS', 'NEQUALS', 'LT', 'LE', 'GT', 'GE'),
    ('left', 'PLUS', 'MINUS'),
    ('left', 'TIMES', 'DIVIDE', 'DIV', 'MOD'),
    ('right', 'UMINUS'),
    ('left', 'DOT', 'ARROW', 'LBRACKET', 'CARET')
)

# Grammar Rules

# Pointer Class Definition to be embedded
pointer_class_code = r'''
class _AlgoSlot:
    def __init__(self, data, key, owner):
        self.data, self.key, self.owner = data, key, owner

    def _get(self):
        return self.data[self.key]

    def _set(self, value):
        self.data[self.key] = value
        self.owner[0].discard(self.owner[1])


class Pointer:
    def __init__(self, var_name=None, namespace=None, index=0, base_var=None, alloc_name=None):
        self.var_name = var_name
        self.namespace = namespace if namespace is not None else {}
        self.index = index
        self.base_var = base_var
        self.alloc_name = alloc_name if alloc_name is not None else var_name
        self._heap_addr = None

    def _get_target_container(self):
        # base_var takes priority — used for record-backed pointers from _algo_allouer_record
        if self.base_var is not None:
            return self.base_var
        # Only after checking base_var do we apply the NIL check on var_name
        if self.var_name is None:
            raise ValueError("Cannot dereference NIL pointer")
        cell = self.namespace.get("_algo_cells", {}).get(self.var_name)
        if cell:
            return cell[0]()
        if self.var_name in self.namespace:
            return self.namespace[self.var_name]
        elif self.var_name in globals():
            return globals()[self.var_name]
        else:
            raise NameError(f"Variable '{self.var_name}' not found")

    def _get(self):
        target = self._get_target_container()
        if isinstance(target, list):
            if not (0 <= self.index < len(target)):
                raise IndexError(f"Segmentation fault: Access out of bounds at index {self.index}")
            return target[self.index]
        if self.index != 0:
             raise IndexError("Segmentation fault: Pointer arithmetic on scalar variable out of bounds")
        return target

    def _get_string(self):
        target = self._get_target_container()
        if isinstance(target, list):
            if not (0 <= self.index < len(target)): return ""
            return _algo_to_string(target[self.index:])
        return str(target)

    
    def _set(self, value):
        target = self._get_target_container()
        if isinstance(target, list):
            if not (0 <= self.index < len(target)):
                raise IndexError(f"Segmentation fault: Write out of bounds at index {self.index}")
            target[self.index] = value
        else:
            if self.index != 0:
                 raise IndexError("Segmentation fault: Pointer arithmetic on scalar variable out of bounds")
            cell = self.namespace.get("_algo_cells", {}).get(self.var_name)
            if cell:
                cell[1](value)
            elif self.var_name in self.namespace:
                self.namespace[self.var_name] = value
            else:
                globals()[self.var_name] = value
        if "_algo_pending" in self.namespace:
            self.namespace["_algo_pending"].discard(self.var_name)
    
    def _assign(self, other):
        # Mutates this pointer to point to what 'other' points to (used for Var parameters)
        if isinstance(other, Pointer):
            self.var_name = other.var_name
            self.namespace = other.namespace
            self.index = other.index
            self.base_var = other.base_var
            self.alloc_name = getattr(other, 'alloc_name', other.var_name)
            self._heap_addr = getattr(other, '_heap_addr', None)
        elif other is None:
            self.var_name = None
            self.namespace = {}
            self.index = 0
            self.base_var = None
            self.alloc_name = None
            self._heap_addr = None
        else:
             raise TypeError("Cannot assign non-pointer to pointer via _assign")

    def _clone(self):
        new_ptr = Pointer(self.var_name, self.namespace, self.index, self.base_var, getattr(self, 'alloc_name', self.var_name))
        new_ptr._heap_addr = self._heap_addr
        return new_ptr

    def __add__(self, offset):
        new_ptr = Pointer(self.var_name, self.namespace, self.index + int(offset), self.base_var, getattr(self, 'alloc_name', self.var_name))
        new_ptr._heap_addr = self._heap_addr
        return new_ptr

    def __sub__(self, offset):
        if isinstance(offset, Pointer):
            return self.index - offset.index
        new_ptr = Pointer(self.var_name, self.namespace, self.index - int(offset), self.base_var, getattr(self, 'alloc_name', self.var_name))
        new_ptr._heap_addr = self._heap_addr
        return new_ptr

    def _cmp_key(self):
        if self._heap_addr is not None:
            return self._heap_addr + self.index
        return self.index

    def __lt__(self, other):
        return isinstance(other, Pointer) and self._cmp_key() < other._cmp_key()

    def __le__(self, other):
        return isinstance(other, Pointer) and self._cmp_key() <= other._cmp_key()

    def __gt__(self, other):
        return isinstance(other, Pointer) and self._cmp_key() > other._cmp_key()

    def __ge__(self, other):
        return isinstance(other, Pointer) and self._cmp_key() >= other._cmp_key()

    def __eq__(self, other):
        if other is None:
            # If it has a heap address or base_var, it's not NIL
            if self._heap_addr is not None or self.base_var is not None:
                return False
            return self.var_name is None
        if isinstance(other, Pointer):
            # Check for heap address equality if both have it
            if self._heap_addr is not None and getattr(other, '_heap_addr', None) is not None:
                return self._heap_addr + self.index == other._heap_addr + other.index
            return (self.var_name == other.var_name and 
                    self.index == other.index and 
                    id(self.base_var) == id(other.base_var))
        return False
    
    def __str__(self):
        if self._heap_addr is not None:
            return f"@{self._heap_addr + self.index}"
        if self.var_name is None:
            return "NIL"
        try:
            lookup_name = self.alloc_name if hasattr(self, 'alloc_name') and self.alloc_name else self.var_name
            if lookup_name in _algo_vars_info:
                info = _algo_vars_info[lookup_name]
                base = info['addr']
                stride = info.get('element_size', 1)
                addr = base + (self.index * stride)
                return f"@{addr}"
            else:
                return f"@{lookup_name}+{self.index}"

        except:
            return "UNKNOWN"

    def __repr__(self):
        return str(self)

    def __getitem__(self, i):
        if isinstance(i, str):
            target = self._get_target_container()
            if isinstance(target, list) and len(target) == 1 and isinstance(target[0], dict):
                target = target[0]
            return target[i]
        return (self + i)._get()

    def __setitem__(self, i, value):
        if isinstance(i, str):
            target = self._get_target_container()
            if isinstance(target, list) and len(target) == 1 and isinstance(target[0], dict):
                target = target[0]
            target[i] = value
            return
        (self + i)._set(value)
'''

def p_program(p):
    '''program : type_block program_subprogram_list ALGORITHME ID SEMICOLON declarations DEBUT statements FIN DOT
               | type_block ALGORITHME ID SEMICOLON declarations DEBUT statements FIN DOT
               | program_subprogram_list ALGORITHME ID SEMICOLON declarations DEBUT statements FIN DOT
               | ALGORITHME ID SEMICOLON declarations DEBUT statements FIN DOT'''
    global symbol_table, scope_stack, parser_errors, indent_level
    indent_level = 0 # Reset indent for the main block (Fix #8)
    
    if len(p) == 11:
        # type_block + subprograms + algo
        algo_name = p[4]
        sub_progs = p[2]
        declarations_code = p[6]
        statements_code = p[8]
    elif len(p) == 10:
        if p[1] and not isinstance(p[1], str):
            # type_block + algo (no subprograms)
            algo_name = p[3]
            sub_progs = ""
            declarations_code = p[5]
            statements_code = p[7]
        else:
            # subprograms + algo (no type_block) -- original
            algo_name = p[3]
            sub_progs = p[1]
            declarations_code = p[5]
            statements_code = p[7]
    else:
        algo_name = p[2]
        sub_progs = ""
        declarations_code = p[4]
        statements_code = p[6]

    # Inject memory map
    import json
    vars_info_json = json.dumps(mem_alloc.vars_info)
    
    # Build the Python code - functions defined in dependency order
    code = f"# Algo: {algo_name}\n"
    code += "\n# Helper functions (dependency order)\n"

    # Helper aliases to avoid shadowing builtins without using 'import builtins' (which is blocked by sandboxes)
    code += "_b_str = str\n"
    code += "_b_int = int\n"
    code += "_b_float = float\n"
    code += "_b_len = len\n"
    code += "_b_range = range\n"
    code += "_b_isinstance = isinstance\n"
    code += "_b_bool = bool\n"
    code += "_b_list = list\n"
    code += "_b_type = type\n"
    code += "_b_input = input\n"
    code += "_b_print = print\n"
    code += "_b_enumerate = enumerate\n"
    code += "_b_abs = abs\n"
    code += "_b_min = min\n"
    code += "_b_max = max\n"
    code += "_b_set = set\n"
    code += "_b_pow = pow\n\n"

    # Draw at declaration time. Keep native values for arithmetic, files and export.
    code += """from random import Random as _AlgoRandom
_algo_rng = _AlgoRandom(globals().get('_algo_seed'))
_algo_letters = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'

def _algo_unset(kind):
    if kind == 'entier':
        return _algo_rng.choice((-1, 1)) * _algo_rng.randint(1, 9999)
    if kind == 'reel':
        return _algo_rng.choice((-1, 1)) * _algo_rng.randint(1, 999999) / 100.0
    if kind == 'booleen':
        return _b_bool(_algo_rng.getrandbits(1))
    return _algo_rng.choice(_algo_letters)

def _algo_unset_string(size):
    length = _algo_rng.randint(1, _b_min(8, size - 1)) if size > 1 else 0
    return [_algo_rng.choice(_algo_letters) for _ in _b_range(length)] + ['#0'] + [None] * (size - length - 1)

"""
    code += f"_algo_global_pending = _algo_pending = _b_set({checks.uninitialized.get('global', [])!r})\n"
    # Records and arrays have value semantics. Copy pointer handles, not their targets.
    code += """def _algo_copy(value):
    if _b_isinstance(value, dict):
        return {k: _algo_copy(v) for k, v in value.items()}
    if _b_isinstance(value, _b_list):
        return [_algo_copy(v) for v in value]
    return value._clone() if hasattr(value, '_clone') else value

"""

    code += """def _algo_index(i):
    if _b_type(i) is not _b_int:
        raise TypeError("Un indice doit être un entier.")
    if i < 0:
        raise IndexError("Indice négatif")
    return i

"""

    # 1. _algo_read - no deps
    code += "_algo_input_buffer = []\n"
    code += "def _algo_read():\n"
    code += "    global _algo_input_buffer\n"
    code += "    while True:\n"
    code += "        if _algo_input_buffer:\n"
    code += "            return _algo_input_buffer.pop(0)\n"
    code += "        try:\n"
    code += "            line = _b_input()\n"
    code += "        except EOFError:\n"
    code += "            return ''\n"
    code += "        if line is None:\n"
    code += "            return ''\n"
    code += "        parts = _b_str(line).strip().split()\n"
    code += "        if parts:\n"
    code += "            _algo_input_buffer.extend(parts)\n\n"

    # 1b. _algo_ecrire - Ecrire without auto-newline; interprets \\n and \\t
    code += "def _algo_ecrire(*args):\n"
    code += "    parts = []\n"
    code += "    for a in args:\n"
    code += "        s = _algo_to_string(a)\n"
    code += "        # Display #0 as the visible null sentinel\n"
    code += "        s = s.replace('#0', chr(0))\n"
    code += "        s = s.replace('\\\\n', '\\n').replace('\\\\t', '\\t')\n"
    code += "        parts.append(s)\n"
    code += "    out_str = ' '.join(parts)\n"
    code += "    if out_str and not out_str.endswith('\\n') and not out_str.endswith(' '):\n"
    code += "        out_str += ' '\n"
    code += "    _b_print(out_str, end='')\n\n"

    # 2. _algo_to_string - no deps; MUST come before assign/concat/longueur
    code += "def _algo_to_string(val):\n"
    code += "    if val is None: return 'NIL'\n"
    code += "    if _b_isinstance(val, _b_bool): return 'Vrai' if val else 'Faux'\n"
    code += "    if _b_isinstance(val, _b_list):\n"
    code += "        res = ''\n"
    code += "        for char in val:\n"
    code += "            if char is None or char == '\\0' or char == '#0': break\n"
    code += "            res += _b_str(char)\n"
    code += "        return res\n"
    code += "    return _b_str(val)\n\n"

    # 3. _algo_assign_fixed_string - depends on _algo_to_string
    code += "def _algo_deref_to_list(target):\n"
    code += "    # Dereference a Pointer to get its backing list\n"
    code += "    if hasattr(target, 'base_var') and target.base_var is not None:\n"
    code += "        return target.base_var\n"
    code += "    if hasattr(target, 'get_target_container'):\n"
    code += "        try: return target.get_target_container()\n"
    code += "        except: pass\n"
    code += "    return target\n\n"

    code += "def _algo_assign_fixed_string(target_list, source_val):\n"
    code += "    target_list = _algo_deref_to_list(target_list)\n"
    code += "    if not _b_isinstance(target_list, _b_list):\n"
    code += "        raise TypeError('Variable Chaine non initialisee. Declarez avec s[N]: Chaine.')\n"
    code += "    limit = _b_len(target_list)\n"
    code += "    s_val = ''\n"
    code += "    if hasattr(source_val, '_get_target_container'):\n"
    code += "        targ = source_val._get_target_container()\n"
    code += "        while hasattr(targ, '_get_target_container'): targ = targ._get_target_container()\n"
    code += "        if _b_isinstance(targ, _b_list):\n"
    code += "            s_val = _algo_to_string(targ[source_val.index:])\n"
    code += "        else:\n"
    code += "            s_val = _algo_to_string(source_val._get_string() if hasattr(source_val, '_get_string') else source_val._get())\n"
    code += "    else:\n"
    code += "        s_val = _algo_to_string(source_val)\n"
    code += "    if '#0' in s_val:\n"
    code += "        s_val = s_val.split('#0')[0]\n"
    code += "    if limit > 0:\n"
    code += "        s_val = s_val[:limit-1]\n"
    code += "        for i in _b_range(_b_len(s_val)):\n"
    code += "            target_list[i] = s_val[i]\n"
    code += "        target_list[_b_len(s_val)] = '#0'\n"
    code += "        for i in _b_range(_b_len(s_val)+1, limit):\n"
    code += "            target_list[i] = None\n"
    code += "    return target_list\n\n"

    # 4. _algo_longueur - depends on _algo_to_string
    code += "def _algo_longueur(val):\n"
    code += "    if val is None: return 0\n"
    code += "    s = _algo_to_string(val)\n"
    code += "    s = s.split('#0')[0] if '#0' in s else s\n"
    code += "    return _b_len(s)\n\n"

    # 4b. _algo_set_char - set a character at 0-based index in a fixed string
    code += "def _algo_set_char(target_list, index, char_val):\n"
    code += "    target_list = _algo_deref_to_list(target_list)\n"
    code += "    if not _b_isinstance(target_list, _b_list):\n"
    code += "        raise TypeError(f\'Cannot set char: not a list (got {_b_type(target_list).__name__})\')\n"
    code += "    idx = _b_int(index)  # 0-based index\n"
    code += "    if 0 <= idx < _b_len(target_list):\n"
    code += "        if char_val == '#0' or char_val is None:\n"
    code += "            target_list[idx] = '#0'\n"
    code += "        else:\n"
    code += "            target_list[idx] = _b_str(char_val)[0]\n"
    code += "    else: raise IndexError('Indice hors limites')\n"
    code += "    return target_list\n\n"

    # 4c. _algo_get_char - get a character at 0-based index from a fixed string
    code += "def _algo_get_char(target_list, index):\n"
    code += "    target_list = _algo_deref_to_list(target_list)\n"
    code += "    if _b_isinstance(target_list, _b_list):\n"
    code += "        idx = _b_int(index)  # 0-based index\n"
    code += "        if 0 <= idx < _b_len(target_list):\n"
    code += "            c = target_list[idx]\n"
    code += "            return c if c is not None and c != '#0' else '#0'\n"
    code += "        raise IndexError('Indice hors limites')\n"
    code += "    s = _b_str(target_list)\n"
    code += "    idx = _b_int(index)\n"
    code += "    return s[idx]\n\n"

    # 5. _algo_concat - depends on _algo_to_string; stops at #0
    code += "def _algo_concat(*args):\n"
    code += "    res = ''\n"
    code += "    for a in args:\n"
    code += "        s = _algo_to_string(a)\n"
    code += "        s = s.split('#0')[0] if '#0' in s else s\n"
    code += "        res += s\n"
    code += "    return res\n\n"

    # 5c. Standard math & string builtins (Abs, Sqrt, Puissance, Min, Max, SousChaine)
    code += "def _algo_abs(x):\n"
    code += "    return _b_abs(x)\n\n"
    code += "def _algo_sqrt(x):\n"
    code += "    import math\n"
    code += "    res = math.sqrt(x)\n"
    code += "    return _b_int(res) if hasattr(res, 'is_integer') and res.is_integer() else res\n\n"
    code += "def _algo_puissance(base, exp):\n"
    code += "    return _b_pow(base, exp)\n\n"
    code += "def _algo_min(*args):\n"
    code += "    if _b_len(args) == 1 and _b_isinstance(args[0], (_b_list, tuple)):\n"
    code += "        return _b_min(args[0])\n"
    code += "    return _b_min(*args)\n\n"
    code += "def _algo_max(*args):\n"
    code += "    if _b_len(args) == 1 and _b_isinstance(args[0], (_b_list, tuple)):\n"
    code += "        return _b_max(args[0])\n"
    code += "    return _b_max(*args)\n\n"
    code += "def _algo_sous_chaine(s, pos, count=None):\n"
    code += "    val = _algo_to_string(s)\n"
    code += "    val = val.split('#0')[0] if '#0' in val else val\n"
    code += "    start = _b_int(pos) - 1\n"
    code += "    if start < 0: start = 0\n"
    code += "    if count is None:\n"
    code += "        return val[start:]\n"
    code += "    c = _b_int(count)\n"
    code += "    if c < 0: return ''\n"
    code += "    return val[start : start + c]\n\n"
    code += "Abs = abs = _algo_abs\n"
    code += "Sqrt = sqrt = _algo_sqrt\n"
    code += "Puissance = puissance = _algo_puissance\n"
    code += "Min = min = _algo_min\n"
    code += "Max = max = _algo_max\n"
    code += "SousChaine = souschaine = _algo_sous_chaine\n"
    code += "Longueur = longueur = _algo_longueur\n"
    code += "Concat = concat = _algo_concat\n\n"

    # 5b. _algo_make_string - create a fresh char-list from a string (for ^^Caractere slot)
    code += "def _algo_make_string(s, max_size=256):\n"
    code += "    s = _b_str(s) if not _b_isinstance(s, _b_str) else s\n"
    code += "    s = s[:max_size - 1]  # leave room for #0\n"
    code += "    arr = [None] * max_size\n"
    code += "    for i, c in _b_enumerate(s):\n"
    code += "        arr[i] = c\n"
    code += "    arr[_b_len(s)] = '#0'\n"
    code += "    return arr\n\n"

    # 6. _algo_read_typed - depends on _algo_assign_fixed_string, _algo_read
    code += "def _algo_read_typed(current_val, input_val=None, target_type_name='CHAINE'):\n"
    code += "    if input_val is None: input_val = _algo_read()\n"
    code += "    t = target_type_name.upper()\n"
    code += "    if 'CHAINE' in t:\n"
    code += "        if _b_isinstance(current_val, _b_list):\n"
    code += "            _algo_assign_fixed_string(current_val, input_val)\n"
    code += "            return current_val\n"
    code += "        return _b_str(input_val)\n"
    code += "    if 'BOOLEEN' in t or (t == 'UNKNOWN' and _b_isinstance(current_val, _b_bool)):\n"
    code += "        s = _b_str(input_val).lower()\n"
    code += "        if s in ['vrai', 'true', '1']: return True\n"
    code += "        if s in ['faux', 'false', '0']: return False\n"
    code += "        raise ValueError(f\"Type mismatch: '{input_val}' n'est pas un Booleen valide.\")\n"
    code += "    elif 'ENTIER' in t or (t == 'UNKNOWN' and _b_isinstance(current_val, _b_int)):\n"
    code += "        try: return _b_int(input_val)\n"
    code += "        except:\n"
    code += "            if input_val == '' or input_val is None: return 0\n"
    code += "            raise ValueError(f\"Type mismatch: '{input_val}' n'est pas un Entier valide.\")\n"
    code += "    elif 'REEL' in t or (t == 'UNKNOWN' and _b_isinstance(current_val, _b_float)):\n"
    code += "        try: return _b_float(input_val)\n"
    code += "        except:\n"
    code += "            if input_val == '' or input_val is None: return 0.0\n"
    code += "            raise ValueError(f\"Type mismatch: '{input_val}' n'est pas un Reel valide.\")\n"

    code += "    return input_val\n\n"

    # 7. memory allocation helpers
    code += "_algo_heap = {}\n"
    code += "_algo_heap_next_addr = 50000\n\n"
    code += "def _algo_allouer(size_in_bytes, element_size=1):\n"
    code += "    global _algo_heap_next_addr\n"
    code += "    if hasattr(size_in_bytes, '_assign') or isinstance(size_in_bytes, Pointer):\n"
    code += "        target_ptr = size_in_bytes\n"
    code += "        sz = 4\n"
    code += "        el_sz = 1\n"
    code += "        addr = _algo_heap_next_addr\n"
    code += "        _algo_heap_next_addr += sz\n"
    code += "        allocated_list = [None]\n"
    code += "        _algo_heap[addr] = allocated_list\n"
    code += "        _algo_vars_info[f'_heap_{addr}'] = {'addr': addr, 'size': sz, 'element_size': el_sz}\n"
    code += "        new_ptr = Pointer(var_name=f'_heap_{addr}', namespace=_algo_heap, index=0, base_var=allocated_list)\n"
    code += "        new_ptr._heap_addr = addr\n"
    code += "        target_ptr._assign(new_ptr)\n"
    code += "        return new_ptr\n"
    code += "    size_in_bytes = int(size_in_bytes)\n"
    code += "    addr = _algo_heap_next_addr\n"
    code += "    _algo_heap_next_addr += size_in_bytes\n"
    code += "    num_elements = size_in_bytes // element_size if element_size > 0 else size_in_bytes\n"
    code += "    allocated_list = [None] * max(1, num_elements)\n"
    code += "    _algo_heap[addr] = allocated_list\n"
    code += "    _algo_vars_info[f'_heap_{addr}'] = {'addr': addr, 'size': size_in_bytes, 'element_size': element_size}\n"
    code += "    ptr = Pointer(var_name=f'_heap_{addr}', namespace=_algo_heap, index=0, base_var=allocated_list)\n"
    code += "    ptr._heap_addr = addr\n"
    code += "    return ptr\n\n"
    
    code += "def _algo_liberer(ptr):\n"
    code += "    if ptr and hasattr(ptr, '_heap_addr'):\n"
    code += "        addr = ptr._heap_addr\n"
    code += "        if addr in _algo_heap:\n"
    code += "            del _algo_heap[addr]\n"
    code += "            ptr.base_var = None\n"
    code += "            ptr.var_name = None\n\n"
    
    # Use the same field order and widths for allocation and Taille(Type).
    record_sizes = {name: mem_alloc.get_type_size(name) for name in record_types}

    code += f"_algo_record_sizes = {record_sizes!r}\n\n"
    code += "def _algo_taille(type_name):\n"
    code += "    if type_name in _algo_record_sizes: return _algo_record_sizes[type_name]\n"
    code += "    t = type_name.lower()\n"
    code += "    if 'pointeur' in t or t.startswith('^'): return 1\n"
    code += "    if 'entier' in t: return 4\n"
    code += "    if 'reel' in t: return 8\n"
    code += "    if 'booleen' in t: return 1\n"
    code += "    if 'caractere' in t: return 4\n"
    code += "    if 'chaine' in t: return 4\n"
    code += "    return 4\n\n"

    # 8. record-aware allocator: wraps an initialised dict in a Pointer
    # Uses index=0 and base_var=record_dict so Pointer._get() returns the dict directly
    code += "def _algo_allouer_record(record_dict):\n"
    code += "    global _algo_heap_next_addr\n"
    code += "    addr = _algo_heap_next_addr\n"
    code += "    _algo_heap_next_addr += 1\n"
    code += "    _algo_heap[addr] = record_dict\n"
    code += "    ptr = Pointer(var_name=None, namespace=None, index=0, base_var=record_dict)\n"
    code += "    ptr._heap_addr = addr\n"
    code += "    return ptr\n\n"


    code += f"global _algo_vars_info\n_algo_vars_info = {vars_info_json}\n\n"
    code += pointer_class_code + "\n"
    body = f"{declarations_code}\n\n{sub_progs}\n\n{statements_code}\n"
    if "_algo_files." in body:
        # The CLI supplies the class directly. Exported Python is also standalone.
        from pathlib import Path
        from textwrap import indent
        runtime = Path(__file__).with_name("binary_files.py").read_text(encoding="utf8")
        code += "\nif '_algo_runtime' not in globals():\n    def _algo_load_runtime():\n"
        code += indent(runtime, "        ") + "\n        return FileRuntime\n"
        code += "    _algo_runtime = _algo_load_runtime()\n"
        code += f"_algo_files = _algo_runtime(globals(), {record_types!r})\n"
        code += "with _algo_files:\n" + indent(body, "    ")
    else:
        code += body

    p[0] = code
    
    # Reset all state for next build if needed
    # (global declarations moved to top of function)
    # But usually reset_parser() is called outside.

def p_program_subprogram_list_single(p):
    '''program_subprogram_list : sub_program'''
    p[0] = p[1]

def p_program_subprogram_list_multiple(p):
    '''program_subprogram_list : program_subprogram_list sub_program'''
    p[0] = f"{p[1]}\n{p[2]}"

def p_declarations_empty(p):
    '''declarations : '''
    p[0] = ""
    # Also ensure allocator is fresh if we start a new declarations block?
    # No, declarations is recursive.

def p_declarations_vars(p):
    '''declarations : declarations VAR var_definitions
                    | declarations CONST const_definitions
                    | declarations TYPE ID EQUALS ENREGISTREMENT DEBUT field_list FIN SEMICOLON
                    | declarations TYPE ID EQUALS ENREGISTREMENT field_list FIN SEMICOLON
                    | declarations sub_program'''
    if len(p) == 4:
        p[0] = f"{p[1]}\n{p[3]}"  # VAR / CONST
    elif len(p) in (10, 9):
        # Inline Type declaration (individual keyword form)
        type_name = p[3]
        field_list = p[7] if len(p) == 10 else p[6]
        _register_type(p, type_name, field_list, 3)
        p[0] = p[1]  # no runtime code added
    else:
        p[0] = f"{p[1]}\n{p[2]}"  # sub_program

# -----------------------------------------------------------------------
# Type block (Enregistrement declarations)  - appears BEFORE Algorithme
# Each record type declaration uses its OWN 'Type' keyword:
#   Type Foo = Enregistrement Debut ... Fin;
#   Type Bar = Enregistrement Debut ... Fin;
# -----------------------------------------------------------------------

def _register_type(p, type_name, field_list, index):
    """Register a record type definition and return None (no runtime code needed)."""
    checks.declare(p, index, type_name, record_types)
    for name, kind in field_list.items():
        base = _extract_array_element_type(kind)
        if base == type_name:
            checks.error(site(p, index), "E3.cycle",
                         f"Le champ « {name} » doit être un pointeur ^{type_name} pour référencer ce type.")
            return
    record_types[type_name] = field_list

def p_type_block_single(p):
    '''type_block : TYPE ID EQUALS ENREGISTREMENT DEBUT field_list FIN SEMICOLON
                  | TYPE ID EQUALS ENREGISTREMENT field_list FIN SEMICOLON'''
    type_name = p[2]
    field_list = p[6] if len(p) == 9 else p[5]
    _register_type(p, type_name, field_list, 2)
    p[0] = None  # no runtime code

def p_type_block_multiple(p):
    '''type_block : type_block TYPE ID EQUALS ENREGISTREMENT DEBUT field_list FIN SEMICOLON
                  | type_block TYPE ID EQUALS ENREGISTREMENT field_list FIN SEMICOLON'''
    type_name = p[3]
    field_list = p[7] if len(p) == 10 else p[6]
    _register_type(p, type_name, field_list, 3)
    p[0] = None

def p_field_list_single(p):
    '''field_list : field_definition'''
    p[0] = p[1]

def p_field_list_multiple(p):
    '''field_list : field_list field_definition'''
    merged = dict(p[1])
    for name in p[2].keys() & merged.keys():
        checks.error(site(p, 2), "E3.doublon", f"Champ « {name} » déjà déclaré.")
    merged.update(p[2])
    p[0] = merged

def p_dimension(p):
    """dimension : NUMBER"""
    if type(p[1]) is not int or p[1] < 1:
        checks.error(site(p), "E3.dimension", "Une dimension doit être un entier strictement positif.")
        p[0] = 1
    else:
        p[0] = p[1]


def p_field_definition(p):
    '''field_definition : ID COLON type SEMICOLON
                        | ID LBRACKET dimension RBRACKET COLON type SEMICOLON'''
    if len(p) == 5:
        p[0] = {p[1]: p[3]}
    else:
        # Array field: store as TABLEAU_<type>_<size>
        p[0] = {p[1]: f"TABLEAU_{p[6]}_{p[3]}"}

def p_field_definition_multi(p):
    '''field_definition : ID COMMA field_definition'''
    name = p[1]
    fdict = p[3]
    if name in fdict:
        checks.error(site(p), "E3.doublon", f"Champ « {name} » déjà déclaré.")
    first_type = next(iter(fdict.values()))
    if first_type.startswith('TABLEAU_'):
        base_type = _extract_array_element_type(first_type)
    else:
        base_type = first_type
    p[0] = {name: base_type, **fdict}

def p_field_definition_array_multi(p):
    '''field_definition : ID LBRACKET dimension RBRACKET COMMA field_definition'''
    name = p[1]
    size = p[3]
    fdict = p[6]
    if name in fdict:
        checks.error(site(p), "E3.doublon", f"Champ « {name} » déjà déclaré.")
    first_type = next(iter(fdict.values()))
    if first_type.startswith('TABLEAU_'):
        base_type = _extract_array_element_type(first_type)
    else:
        base_type = first_type
    p[0] = {name: f"TABLEAU_{base_type}_{size}", **fdict}

# Memory Allocation Helper
class MemoryAllocator:
    def __init__(self, start_address=1000):
        self.next_address = start_address
        self.vars_info = {} # name -> {'addr': int, 'size': int, 'type': str}

    def allocate(self, name, type_name, count=1):
        size = self.get_type_size(type_name) * count
        addr = self.next_address
        self.next_address += size
        self.vars_info[name] = {'addr': addr, 'size': size, 'element_size': self.get_type_size(type_name), 'type': type_name}
        return addr

    def get_type_size(self, type_name):
        t = type_name.upper()
        # 1. Check if it's a known record type
        if type_name in record_types:
            fields = record_types[type_name]
            return sum(self.get_type_size(ft) for ft in fields.values())
        
        # 2. Handle pointer types
        if t.startswith('POINTEUR') or t.startswith('^'):
            return 1 # Algorithmic address unit
            
        # 3. Handle base types
        if t in ('ENTIER', 'ENTIER_TYPE'): return 4
        if t in ('REEL', 'REEL_TYPE'): return 8
        if t in ('BOOLEEN', 'BOOLEEN_TYPE'): return 1
        if t in ('CARACTERE', 'CARACTERE_TYPE'): return 4
        
        # 4. Handle Chaine and Arrays
        if t.startswith('TABLEAU_CHAINE_'):
            try: return 4 * int(t.split('_')[-1])
            except: return 1
        if t in ('CHAINE', 'CHAINE_TYPE'): return 4
        
        if t.startswith('TABLEAU_'):
            parts = t.split('_')
            try:
                # Format: TABLEAU_ELEMENTTYPE_SIZE
                n = int(parts[-1])
                elem_type = '_'.join(parts[1:-1])
                return n * self.get_type_size(elem_type)
            except:
                return 4
                
        return 4 # Default

mem_alloc = MemoryAllocator()

def p_var_definitions(p):
    '''var_definitions : var_definitions var_definition
                       | var_definition'''
    if len(p) == 3:
        p[0] = f"{p[1]}{p[2]}"
    else:
        p[0] = p[1]

def p_var_definition(p):
    '''var_definition : var_list SEMICOLON'''
    # p[1] is (code, type)
    if isinstance(p[1], tuple):
        p[0] = f"{p[1][0]}\n"
    else:
        p[0] = f"{p[1]}\n"

def p_const_definitions(p):
    '''const_definitions : const_definitions const_definition
                         | const_definition'''
    if len(p) == 3:
        p[0] = f"{p[1]}{p[2]}"
    else:
        p[0] = p[1]

def p_const_definition(p):
    '''const_definition : const_list SEMICOLON'''
    p[0] = f"{p[1]}\n"


def p_var_list_multiple(p):
    '''var_list : ID COMMA var_list'''
    var_name = p[1]
    prev_code, type_name = p[3]
    if type_name.upper() in ('CHAINE', 'CHAINE_TYPE') and '[' not in var_name:
        parser_errors.append({"line": p.lineno(1), "column": 0,
            "message": f"Variables de type Chaine doivent avoir une taille fixe (ex: {var_name}[10]: Chaine)",
            "type": "Semantic Error", "error_code": "E2.4"})
    
    add_variable(p, var_name, type_name)
    alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
    mem_alloc.allocate(alloc_name, type_name)
    
    init_val = "Pointer()" if type_name.startswith(("POINTEUR", "^")) else get_default_value(type_name)
    code = f"{get_indent()}{var_name} = {init_val}\n{prev_code}"
    p[0] = (code, type_name)

def p_var_list_array_multiple(p):
    '''var_list : ID LBRACKET dimension RBRACKET COMMA var_list'''
    var_name = p[1]
    size = int(p[3])
    prev_code, type_name = p[6]
    
    # This handles both Chaine[N] and Type[N]
    if type_name.upper() in ('CHAINE', 'CHAINE_TYPE'):
        add_variable(p, var_name, 'CHAINE')
        alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
        mem_alloc.allocate(alloc_name, 'CHAINE', count=size)
        code = f"{get_indent()}{var_name} = _algo_unset_string({size})\n{prev_code}"
        p[0] = (code, type_name)
    else:
        arr_type = f"TABLEAU_{type_name}_{size}"
        add_variable(p, var_name, arr_type)
        alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
        mem_alloc.allocate(alloc_name, type_name, count=size)
        code = f"{get_indent()}{var_name} = {get_default_value(arr_type)}\n{prev_code}"
        p[0] = (code, type_name)


def p_var_list_tableau(p):
    '''var_list : ID COLON TABLEAU DE type'''
    var_name = p[1]
    arr_type = f"TABLEAU_{p[5]}"
    add_variable(p, var_name, arr_type)
    
    alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
    mem_alloc.allocate(alloc_name, p[5], count=1) # Treat as pointer to array?
    
    p[0] = (f"{get_indent()}{var_name} = []", p[5])

def p_var_list_matrix_multiple(p):
    '''var_list : ID LBRACKET dimension RBRACKET LBRACKET dimension RBRACKET COMMA var_list'''
    var_name = p[1]
    rows = int(p[3])
    cols = int(p[6])
    prev_code, type_name = p[9]
    
    mat_type = f"MATRICE_{type_name}_{rows}_{cols}"
    add_variable(p, var_name, mat_type)
    
    # Allocate memory for matrix (rows * cols)
    size = rows * cols
    alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
    mem_alloc.allocate(alloc_name, type_name, count=size)
    
    code = f"{get_indent()}{var_name} = {get_default_value(mat_type)}\n{prev_code}"
    
    p[0] = (code, type_name)

def p_var_list_matrix(p):
    '''var_list : ID LBRACKET dimension RBRACKET LBRACKET dimension RBRACKET COLON type'''
    var_name = p[1]
    var_type = p[9]
    mat_type = f"MATRICE_{var_type}_{p[3]}_{p[6]}"
    add_variable(p, var_name, mat_type)
    
    # Allocate memory for matrix (rows * cols)
    size = int(p[3]) * int(p[6])
    alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
    mem_alloc.allocate(alloc_name, var_type, count=size)
    
    code = f"{get_indent()}{var_name} = {get_default_value(mat_type)}"
    
    p[0] = (code, var_type)

def p_var_list_record(p):
    '''var_list : ID COLON type'''
    # Catches record types as well as plain scalars
    # (Scalar case handled in p_var_list_scalar; this is the fallback for user-defined types)
    var_name = p[1]
    var_type = p[3]

    if var_type in record_types:
        add_variable(p, var_name, var_type)
        alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
        mem_alloc.allocate(alloc_name, var_type)
        init_expr = _build_record_init(var_type)
        code = f"{get_indent()}{var_name} = {init_expr} # {var_type}"
        p[0] = (code, var_type)
    else:
        # Delegate same logic as p_var_list_scalar
        if var_type.upper() in ('CHAINE', 'CHAINE_TYPE'):
            error_msg = f"Variables de type Chaine doivent avoir une taille fixe (ex: {var_name}[10]: Chaine)"
            parser_errors.append({"line": p.lineno(1), "column": 0, "message": error_msg,
                                   "type": "Semantic Error", "error_code": "E2.4"})
        add_variable(p, var_name, var_type)
        alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
        mem_alloc.allocate(alloc_name, var_type)
        if var_type.startswith("FICHIER:"):
            code = f"{get_indent()}{var_name} = {get_default_value(var_type)}"
        elif var_type.upper().startswith('POINTEUR_') or var_type.upper() == 'POINTEUR' or var_type.startswith('^'):
            code = f"{get_indent()}{var_name} = Pointer() # {var_type}"
        else:
            code = f"{get_indent()}{var_name} = {get_default_value(var_type)} # {var_type}"
        p[0] = (code, var_type)

def p_var_list_record_array(p):
    '''var_list : ID LBRACKET dimension RBRACKET COLON type'''
    var_name = p[1]
    var_type = p[6]
    size = int(p[3])

    if var_type in record_types:
        add_variable(p, var_name, f"TABLEAU_{var_type}_{size}")
        alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
        mem_alloc.allocate(alloc_name, var_type, count=size)
        init_expr = _build_record_init(var_type)
        code = f"{get_indent()}{var_name} = [{init_expr} for _ in _b_range({size})] # Tableau de {var_type}"
        p[0] = (code, var_type)
    elif var_type.upper() in ('CHAINE', 'CHAINE_TYPE'):
        add_variable(p, var_name, 'CHAINE')
        alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
        mem_alloc.allocate(alloc_name, var_type, count=size)
        code = f"{get_indent()}{var_name} = _algo_unset_string({size})"
        p[0] = (code, var_type)
    else:
        final_type = f"TABLEAU_{var_type}_{size}"
        add_variable(p, var_name, final_type)
        alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
        mem_alloc.allocate(alloc_name, var_type, count=size)
        code = f"{get_indent()}{var_name} = {get_default_value(final_type)}"
        p[0] = (code, var_type)

def p_const_list(p):
    '''const_list : ID EQUALS value
                  | ID EQUALS value COMMA const_list'''
    var_name = p[1]
    val_tuple = p[3]
    val_code = val_tuple[0] if isinstance(val_tuple, tuple) else str(val_tuple)
    val_type = val_tuple[1] if isinstance(val_tuple, tuple) else 'UNKNOWN'

    add_variable(p, var_name, val_type)
    alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
    constants.add(alloc_name)
    mem_alloc.allocate(alloc_name, val_type)

    if len(p) == 4:
        p[0] = f"{get_indent()}{var_name} = {val_code}"
    else:
        p[0] = f"{get_indent()}{var_name} = {val_code}\n{p[5]}"

def p_sub_program(p):
    '''sub_program : function_definition
                   | procedure_definition'''
    p[0] = p[1]

def p_function_head(p):
    '''function_head : FONCTION ID LPAREN'''
    name = p[2]
    checks.declare(p, 2, name, checks.signatures)
    push_scope(name)
    globals_modified_in_subprogram[name] = set()
    global current_subprogram_type
    current_subprogram_type = 'function'
    p[0] = name

def p_procedure_head(p):
    '''procedure_head : PROCEDURE ID LPAREN'''
    name = p[2]
    checks.declare(p, 2, name, checks.signatures)
    push_scope(name)
    globals_modified_in_subprogram[name] = set()
    global current_subprogram_type
    current_subprogram_type = 'procedure'
    p[0] = name

def parameter_setup(name, param_list):
    clone_stmts = ""
    var_indices = set()
    for idx, (param_name, param_type) in enumerate(param_list):
        if param_name in current_subprogram_var_params and not param_type.startswith("FICHIER:"):
            var_indices.add(idx)
            if aggregate(param_type):
                clone_stmts += (f"    if _b_isinstance({param_name}, tuple):\n"
                                f"        {param_name}, _algo_owner_{param_name} = {param_name}\n"
                                f"    else:\n"
                                f"        _algo_owner_{param_name} = (_b_set(), {param_name!r})\n")
        elif param_type in record_types or param_type.upper() == "CHAINE":
            clone_stmts += f"    {param_name} = _algo_copy({param_name})\n"
        if not param_type.startswith("FICHIER:") and ('POINTEUR' in param_type or param_type == 'POINTEUR' or param_type.startswith('^')) and param_name not in current_subprogram_var_params:
            clone_stmts += (
                f"    {param_name} = {param_name}._clone() if hasattr({param_name}, '_clone') "
                f"else (Pointer(\"{param_name}\", locals(), index=0, base_var={param_name}) "
                f"if _b_isinstance({param_name}, _b_list) else {param_name})\n"
            )
    return clone_stmts + local_accessors(name), var_indices


def p_function_definition(p):
    '''function_definition : function_head parameter_list RPAREN COLON type SEMICOLON sub_program_body
                           | function_head parameter_list RPAREN COLON type sub_program_body'''
    name = p[1]
    ret_type = p[5]
    function_return_types[name] = ret_type
    params_code, param_list = p[2]
    body_code = p[7] if len(p) == 8 else p[6]
    pop_scope()
    global current_subprogram_type
    current_subprogram_type = None
    global current_subprogram_var_params

    clone_stmts, var_indices = parameter_setup(name, param_list)
            
    checks.procedure(p, name, param_list, var_indices, function_return_types.get(name), check_type_compatibility)
    subprogram_var_param_indices[name] = var_indices
    current_subprogram_var_params = set()
    
    global_vars = globals_modified_in_subprogram.get(name, set())
    global_stmt = f"    global {', '.join(global_vars)}\n" if global_vars else ""
    
    p[0] = (f"def {name}({params_code}):\n{global_stmt}{clone_stmts}{body_code}\n"
            f"    raise ValueError('La fonction « {name} » se termine sans Retourner.')\n")

def p_procedure_definition(p):
    '''procedure_definition : procedure_head parameter_list RPAREN SEMICOLON sub_program_body
                            | procedure_head parameter_list RPAREN sub_program_body'''
    name = p[1]
    params_code, param_list = p[2]
    body_code = p[5] if len(p) == 6 else p[4]
    pop_scope()
    global current_subprogram_type
    current_subprogram_type = None
    global current_subprogram_var_params

    clone_stmts, var_indices = parameter_setup(name, param_list)
            
    checks.procedure(p, name, param_list, var_indices, function_return_types.get(name), check_type_compatibility)
    subprogram_var_param_indices[name] = var_indices
    current_subprogram_var_params = set()
    
    global_vars = globals_modified_in_subprogram.get(name, set())
    global_stmt = f"    global {', '.join(global_vars)}\n" if global_vars else ""
    
    p[0] = f"def {name}({params_code}):\n{global_stmt}{clone_stmts}{body_code}\n"

def p_parameter_list_empty(p):
    '''parameter_list : '''
    p[0] = ("", [])

def p_parameter_list_single(p):
    '''parameter_list : parameter_declaration'''
    p[0] = (p[1][0], [p[1][1]])

def p_parameter_list_multiple(p):
    '''parameter_list : parameter_declaration COMMA parameter_list'''
    p[0] = (f"{p[1][0]}, {p[3][0]}", [p[1][1]] + p[3][1])

def p_parameter_declaration_simple(p):
    '''parameter_declaration : ID COLON type
                             | VAR ID COLON type'''
    if len(p) == 4:
        name = p[1]
        type_name = p[3]
    else:
        # p[1] is 'VAR'
        name = p[2]
        type_name = p[4]
        global current_subprogram_var_params
        # Ensure the set exists before adding
        if 'current_subprogram_var_params' not in globals() or current_subprogram_var_params is None:
             current_subprogram_var_params = set()
        current_subprogram_var_params.add(name)
        
    add_variable(p, name, type_name)
    alloc_name = f"{scope_stack[-1]}.{name}"
    mem_alloc.allocate(alloc_name, type_name)
    p[0] = (name, (name, type_name))

def p_parameter_declaration_array(p):
    '''parameter_declaration : ID LBRACKET dimension RBRACKET COLON type
                             | VAR ID LBRACKET dimension RBRACKET COLON type'''
    if len(p) == 7:
        name = p[1]
        size = int(p[3])
        base_t = p[6]
    else:
        name = p[2]
        size = int(p[4])
        base_t = p[7]
        global current_subprogram_var_params
        if 'current_subprogram_var_params' not in globals() or current_subprogram_var_params is None:
             current_subprogram_var_params = set()
        current_subprogram_var_params.add(name)

    type_name = 'CHAINE' if str(base_t).upper() in ('CHAINE', 'CHAINE_TYPE') else f"TABLEAU_{base_t}_{size}"
    add_variable(p, name, type_name)
    alloc_name = f"{scope_stack[-1]}.{name}"
    mem_alloc.allocate(alloc_name, base_t, count=size)
    p[0] = (name, (name, type_name))

def p_parameter_declaration_matrix(p):
    '''parameter_declaration : ID LBRACKET dimension RBRACKET LBRACKET dimension RBRACKET COLON type
                             | VAR ID LBRACKET dimension RBRACKET LBRACKET dimension RBRACKET COLON type'''
    if len(p) == 10:
        name = p[1]
        rows = int(p[3])
        cols = int(p[6])
        type_name = p[9]
    else:
        name = p[2]
        rows = int(p[4])
        cols = int(p[7])
        type_name = p[10]
        global current_subprogram_var_params
        if 'current_subprogram_var_params' not in globals() or current_subprogram_var_params is None:
             current_subprogram_var_params = set()
        current_subprogram_var_params.add(name)
        
    mat_type = f"MATRICE_{type_name}_{rows}_{cols}"
    add_variable(p, name, mat_type)
    alloc_name = f"{scope_stack[-1]}.{name}"
    total_size = rows * cols
    mem_alloc.allocate(alloc_name, type_name, count=total_size)
    mem_alloc.vars_info[alloc_name]['type'] = f"MATRICE_{rows}x{cols}"
    p[0] = (name, (name, mat_type))

def p_sub_program_body_start(p):
    '''sub_program_body_start : '''
    increase_indent()
    global current_subprogram_var_params
    if 'current_subprogram_var_params' not in globals():
         current_subprogram_var_params = set()

def p_sub_program_body_vars(p):
    '''sub_program_body : VAR sub_program_body_start var_definitions DEBUT statements FIN SEMICOLON'''
    vars_code = p[3]
    stats_code = p[5]
    decrease_indent()
    pending = checks.uninitialized.get(scope_stack[-1], [])
    p[0] = f"    _algo_pending = _b_set({pending!r})\n{vars_code}\n{stats_code}"

def p_sub_program_body_no_vars(p):
    '''sub_program_body : sub_program_body_start DEBUT statements FIN SEMICOLON'''
    stats_code = p[3]
    decrease_indent()
    p[0] = f"    _algo_pending = _b_set()\n{stats_code}"

def p_statement_return(p):
    '''statement : RETOURNER expression SEMICOLON'''
    global current_subprogram_type
    if current_subprogram_type != 'function':
        error_msg = f"Erreur semantique: RETOURNER n'est autorise que dans une FONCTION."
        parser_errors.append({
            "line": p.lineno(1),
            "column": 0,
            "message": error_msg,
            "type": "Semantic Error",
            "error_code": "E5.1"
        })
    expr_code, expr_type = p[2]
    checks.returns.setdefault(scope_stack[-1], []).append((site(p), expr_type))
    p[0] = f"{get_indent()}return {expr_code}"

def p_statement_open(p):
    """statement : ID ASSIGN OUVRIR LPAREN argument_list RPAREN SEMICOLON
                 | OUVRIR LPAREN argument_list RPAREN SEMICOLON"""
    if len(p) == 8:
        handle = p[1]
        file_type, _ = find_variable(handle)
        values, types = p[5]
    else:
        # A 1.4 program passes the handle as the first argument.
        values, types = p[3]
        handle = values[0] if values else ""
        file_type = types[0] if types else ""
        values, types = values[1:], types[1:]
    if len(values) != 2 or not file_type.startswith("FICHIER:"):
        file_error(p, 'Utilisez f := Ouvrir("notes.bin", Lecture) avec une variable de type Fichier.')
        p[0] = get_indent() + "pass"
        return
    filename, mode = values
    if types[0].upper() not in ("CHAINE", "CHAINE_TYPE"):
        file_error(p, "Le nom du fichier doit être une chaîne.")
    if mode.lower() in ("lecture", "ecriture", "miseajour", "ajout"):
        if checks.uses and checks.uses[-1][2] == mode:
            checks.modes.add(checks.uses[-1][0])
        mode = repr(mode)
    elif types[1].upper() not in ("CHAINE", "CHAINE_TYPE"):
        file_error(p, "Mode attendu : Lecture, Ecriture, MiseAJour ou Ajout.")
    # Reuse the typed handle allocated by the declaration, including Var parameters.
    p[0] = f"{get_indent()}{handle}.open({filename}, {mode})"


def p_expression_call(p):
    '''expression : ID LPAREN argument_list RPAREN'''
    name = p[1]
    args_exprs, args_types = p[3]
    op = name.lower()
    builtin = {"fermer": ("close", 1, "VOID"),
               "pointer": ("move", 2, "VOID"), "position": ("position", 1, "ENTIER"),
               "taillefichier": ("length", 1, "ENTIER"), "finfichier": ("eof", 1, "BOOLEEN")}
    if op in builtin and name not in subprogram_var_param_indices:
        method, count, result = builtin[op]
        if len(args_exprs) != count or not args_types[0].startswith("FICHIER:"):
            file_error(p, f"{name} attend un fichier en premier argument et {count} argument(s) au total.")
            p[0] = ("None", result)
            return
        if op == "pointer":
            if args_types[1].upper() not in ("ENTIER", "ENTIER_TYPE", "UNKNOWN"):
                file_error(p, "Pointer attend un déplacement entier en octets.")
            # A dynamic type has no fixed binary stride. Never use its RAM placeholder.
            args_exprs[1] = args_exprs[1].replace("_algo_taille(", "_algo_files.codec.fixed(")
        p[0] = (f"{args_exprs[0]}.{method}({', '.join(args_exprs[1:])})", result)
        return
    checks.calls.append((site(p), scope_stack[-1], name, args_exprs, args_types))
    var_indices = subprogram_var_param_indices.get(name, set())
    
    transformed_args = []
    if name not in checks.signatures and name != scope_stack[-1]:
        checks.forwards.add(name)
    params = checks.signatures.get(name, checks.prototypes.get(name, ([],)))[0]
    # A recursive call is parsed before the closing Fin of its own definition.
    if is_local_scope() and scope_stack[-1] == name:
        params = list(get_current_scope().items())
        var_indices = {i for i, (n, t) in enumerate(params)
                       if n in current_subprogram_var_params and not t.startswith("FICHIER:")}
    for idx, (arg_code, arg_type) in enumerate(zip(args_exprs, args_types)):
        if idx not in var_indices:
            transformed_args.append(arg_code)
            continue
        expected = params[idx][1]
        cell = slot(arg_code)
        if aggregate(expected):
            owner = owner_for(cell[0] if cell else arg_code)
            transformed_args.append(f"({arg_code}, {owner})")
        elif expected.startswith("POINTEUR_"):
            transformed_args.append(arg_code)
        elif arg_code.endswith("._get()") and scalar_reference(arg_code[:-7], arg_type):
            transformed_args.append(arg_code[:-7])
            args_exprs[idx] = arg_code[:-7]
        elif cell:
            root, base, key = cell
            transformed_args.append(f"_AlgoSlot({base}, {key}, {owner_for(root)})")
        elif arg_code.isidentifier():
            transformed_args.append(address_of(arg_code))
        else:
            transformed_args.append(arg_code)

    lower_name = name.lower()
    target = BUILTINS[lower_name][0] if lower_name in BUILTINS and name not in subprogram_var_param_indices else name
    call_code = f"{target}({', '.join(transformed_args)})"
    if name in function_return_types:
        ret_type = function_return_types[name]
    elif lower_name == 'abs':
        ret_type = args_types[0] if args_types else 'ENTIER'
    elif lower_name == 'sqrt':
        ret_type = 'REEL'
    elif lower_name == 'puissance':
        ret_type = 'ENTIER' if (args_types and args_types[0] == 'ENTIER' and len(args_types) > 1 and args_types[1] == 'ENTIER') else 'REEL'
    elif lower_name in ('min', 'max'):
        if len(args_types) == 1:
            ret_type = _extract_array_element_type(args_types[0])
        elif any(t.upper() == "REEL" for t in args_types):
            ret_type = 'REEL'
        else:
            ret_type = args_types[0] if args_types else 'UNKNOWN'
    elif lower_name == 'souschaine':
        ret_type = 'CHAINE'
    elif lower_name == 'longueur':
        ret_type = 'ENTIER'
    elif lower_name == 'concat':
        ret_type = 'CHAINE'
    else:
        ret_type = function_return_types.get(name, 'UNKNOWN')
    
    p[0] = (call_code, ret_type)

def p_argument_list_empty(p):
    '''argument_list : '''
    p[0] = ([], [])

def p_argument_list_single(p):
    '''argument_list : expression'''
    p[0] = ([p[1][0]], [p[1][1]])

def p_argument_list_multiple(p):
    '''argument_list : expression COMMA argument_list'''
    p[0] = ([p[1][0]] + p[3][0], [p[1][1]] + p[3][1])

def p_type_file(p):
    '''type : ID DE type
            | ID DE type LBRACKET dimension RBRACKET
            | ID DE type LBRACKET dimension RBRACKET LBRACKET dimension RBRACKET'''
    if p[1].lower() != 'fichier' or p[3].startswith("FICHIER:"):
        file_error(p, "Déclaration attendue : Fichier de Type.")
    element = p[3]
    if len(p) == 7:
        element = f"TABLEAU_{element}_{p[5]}"
    elif len(p) == 10:
        element = f"MATRICE_{element}_{p[5]}_{p[8]}"
    p[0] = "FICHIER:" + element


def p_type(p):
    '''type : ENTIER_TYPE
            | REEL_TYPE
            | CHAINE_TYPE
            | BOOLEEN_TYPE
            | CARACTERE_TYPE
            | CARET type
            | ID'''
    if len(p) == 2:
        val = p[1]
        # If it's an ID that matches a registered record type, use it directly
        if val.lower() == "fichier" and val not in record_types:
            p[0] = "FICHIER:"
        elif val in record_types:
            p[0] = val
        else:
            if p.slice[1].type == "ID":
                checks.types.append((site(p), val))
            p[0] = val
    else:
        base_type = p[2]
        p[0] = f'POINTEUR_{base_type}'

# -----------------------------------------------------------------------
# Field access expressions  (record.field  and  ptr->field)
# -----------------------------------------------------------------------

def p_expression_field_access(p):
    '''expression : expression DOT ID'''
    rec_code, rec_type = p[1]
    field_name = p[3]
    # Determine the type of this field from the record_types registry
    field_type = 'UNKNOWN'
    if p[2] == '.' and rec_type.startswith("POINTEUR_"):
        checks.error(site(p, 2), "E3.acces", "Utilisez -> pour accéder au champ d’un pointeur.")
    if rec_type in record_types:
        field_type = record_types[rec_type].get(field_name, 'UNKNOWN')
        if field_type == 'UNKNOWN':
            parser_errors.append({
                "line": p.lineno(3),
                "column": 0,
                "message": f"Champ inconnu: '{field_name}' n'existe pas dans l'enregistrement {rec_type}",
                "type": "Semantic Error"
            })
    p[0] = (f"{rec_code}['{field_name}']", field_type)

def p_expression_arrow_access(p):
    '''expression : expression ARROW ID'''
    ptr_code, ptr_type = p[1]
    field_name = p[3]
    # Determine the record type that this pointer points to
    if ptr_type in record_types:
        checks.error(site(p, 2), "E3.acces", "Utilisez le point pour accéder au champ d’un enregistrement.")
    rec_type = ptr_type.replace('POINTEUR_', '', 1) if ptr_type.startswith('POINTEUR_') else 'UNKNOWN'
    field_type = 'UNKNOWN'
    if rec_type in record_types:
        field_type = record_types[rec_type].get(field_name, 'UNKNOWN')
        if field_type == 'UNKNOWN':
            parser_errors.append({
                "line": p.lineno(3),
                "column": 0,
                "message": f"Champ inconnu: '{field_name}' n'existe pas dans l'enregistrement {rec_type}",
                "type": "Semantic Error"
            })
    # ->field is shorthand for (ptr^).field, i.e. ptr._get()[field]
    p[0] = (f"({ptr_code})._get()['{field_name}']", field_type)

# -----------------------------------------------------------------------
# Field assignment statements  (rec.field := val  and  ptr->field := val)
# -----------------------------------------------------------------------

def p_statement_assign_field(p):
    '''statement : expression DOT ID ASSIGN expression SEMICOLON'''
    rec_code, rec_type = p[1]
    field_name = p[3]
    val_code, val_type = p[5]
    field_type = 'UNKNOWN'
    if p[2] == '.' and rec_type.startswith("POINTEUR_"):
        checks.error(site(p, 2), "E3.acces", "Utilisez -> pour accéder au champ d’un pointeur.")
    if rec_type in record_types:
        field_type = record_types[rec_type].get(field_name, 'UNKNOWN')
        if field_type == 'UNKNOWN':
            parser_errors.append({
                "line": p.lineno(3),
                "column": 0,
                "message": f"Champ inconnu: '{field_name}' n'existe pas dans l'enregistrement {rec_type}",
                "type": "Semantic Error"
            })
    if field_type != 'UNKNOWN' and val_type != 'UNKNOWN':
        if not check_type_compatibility(field_type, val_type):
            parser_errors.append({
                "line": p.lineno(3),
                "column": 0,
                "message": f"Type mismatch: Cannot assign {val_type} to {field_name} ({field_type})",
                "type": "Semantic Error"
            })
    if field_type.upper().startswith('TABLEAU_CHAINE_'):
        p[0] = f"{get_indent()}{rec_code}['{field_name}'] = _algo_assign_fixed_string({rec_code}['{field_name}'], {val_code})"
    else:
        p[0] = f"{get_indent()}_tmp_val = {val_code}\n{get_indent()}{rec_code}['{field_name}'] = _algo_copy(_tmp_val)"
    p[0] += mark_written(rec_code)

def p_statement_assign_arrow_field(p):
    '''statement : expression ARROW ID ASSIGN expression SEMICOLON'''
    ptr_code, ptr_type = p[1]
    field_name = p[3]
    val_code, val_type = p[5]
    # ptr->field := val  is  ptr._get()['field'] = val
    if ptr_type in record_types:
        checks.error(site(p, 2), "E3.acces", "Utilisez le point pour accéder au champ d’un enregistrement.")
    rec_type = ptr_type.replace('POINTEUR_', '', 1) if ptr_type.startswith('POINTEUR_') else 'UNKNOWN'
    field_type = 'UNKNOWN'
    if rec_type in record_types:
        field_type = record_types[rec_type].get(field_name, 'UNKNOWN')
        if field_type == 'UNKNOWN':
            parser_errors.append({
                "line": p.lineno(3),
                "column": 0,
                "message": f"Champ inconnu: '{field_name}' n'existe pas dans l'enregistrement {rec_type}",
                "type": "Semantic Error"
            })
    if field_type != 'UNKNOWN' and val_type != 'UNKNOWN':
        if not check_type_compatibility(field_type, val_type):
            parser_errors.append({
                "line": p.lineno(3),
                "column": 0,
                "message": f"Type mismatch: Cannot assign {val_type} to {field_name} ({field_type})",
                "type": "Semantic Error"
            })
    if field_type.upper().startswith('TABLEAU_CHAINE_'):
        p[0] = f"{get_indent()}({ptr_code})._get()['{field_name}'] = _algo_assign_fixed_string(({ptr_code})._get()['{field_name}'], {val_code})"
    else:
        p[0] = f"{get_indent()}_tmp_val = {val_code}\n{get_indent()}({ptr_code})._get()['{field_name}'] = _algo_copy(_tmp_val)"

def p_statements(p):
    '''statements : statements statement
                  | statement'''
    index = len(p) - 1
    statement = p[index]
    if p.parser.debug_lines and statement:
        # Tag only the entry line of each instruction, excluding generated helpers.
        # A Python context manager revisits its header on exit. Map the Algo
        # breakpoint to a single entry line so F10 consumes just one value.
        if statement.lstrip().startswith("with "):
            # A bare pass has no line event on Python 3.8 and 3.9.
            statement = get_indent() + f"_algo_read_line = {p.lineno(index)}\n" + statement
        first, newline, rest = statement.partition("\n")
        statement = f"{first}  # @algo {p.lineno(index)}{newline}{rest}"
    p[0] = f"{p[1]}\n{statement}" if index == 2 else statement


def p_statement_expression(p):
    '''statement : expression SEMICOLON'''
    expr_code, expr_type = p[1]
    # A standalone comparison discards its result and usually hides a typo.
    import re
    statement = p.lexer.lexdata[p.lexpos(1):p.lexpos(2)]
    match = re.match(r"[a-zA-Z_éÉ]\w*\s*(=)", statement)
    if match:
        line, column = site(p)
        checks.error((line, column + match.start(1)), "E2.affectation",
                     "Utilisez := pour affecter une valeur. Le signe = compare deux valeurs.")
    p[0] = f"{get_indent()}{expr_code}"

def check_allocation_semantic(p, var_name, expr_code, is_array_access=False):
    if '_algo_allouer(' in expr_code:
        var_type, _ = find_variable(var_name)
        if var_type == 'UNKNOWN': return
        var_type = var_type.upper()
        
        # Try to infer the base type we're alllocating for
        alloc_base = 'UNKNOWN'
        import re
        m = re.search(r"_algo_taille\('([^']+)'\)", expr_code)
        if m:
            alloc_type = m.group(1).upper()
            alloc_base = alloc_type.replace('^', '').replace('POINTEUR_', '').replace('_TYPE', '').upper()
            
            var_ptr_count = var_type.count('^') + var_type.count('POINTEUR_')
            var_base = var_type.replace('^', '').replace('POINTEUR_', '').replace('_TYPE', '').upper()
            alloc_ptr_count = alloc_type.count('^') + alloc_type.count('POINTEUR_')
            
            expected_diff = 2 if is_array_access else 1
            if var_base != alloc_base or var_ptr_count != alloc_ptr_count + expected_diff:
                error_msg = f"Erreur semantique: Impossible d'allouer espace '{alloc_type}' pour '{var_name}' (Type declare: {var_type})"
                parser_errors.append({
                    "line": p.lineno(1),
                    "column": 0,
                    "message": error_msg,
                    "type": "Semantic Error",
                    "error_code": "E3.2"
                })
        
        # Multiple check (even if taille() wasn't used)
        # Determine the stride from the variable's type
        # var_type can be POINTEUR_ENTIER or TABLEAU_ENTIER etc.
        base_type = var_type
        if var_type.startswith('POINTEUR_'):
            base_type = var_type[9:]
        elif var_type.startswith('TABLEAU_'):
            base_type = _extract_array_element_type(var_type)
        
        stride = mem_alloc.get_type_size(base_type)
        if stride == 4 and 'UNKNOWN' in base_type: stride = 1 # Be conservative
        
        try:
            m_size = re.search(r"_algo_allouer\((.+)\)", expr_code)
            if m_size:
                size_expr = m_size.group(1).strip()
                if size_expr.isdigit():
                    size_val = int(size_expr)
                    if size_val % stride != 0:
                        error_msg = f"Erreur semantique: La taille allouee ({size_val}) pour {var_name} doit etre un multiple de taille({base_type})={stride}"
                        parser_errors.append({
                            "line": p.lineno(1),
                            "column": 0,
                            "message": error_msg,
                            "type": "Semantic Error",
                            "error_code": "E3.4"
                        })
        except:
            pass

def p_statement_assign(p):
    '''statement : ID ASSIGN expression SEMICOLON'''
    checks.use(p, scope_stack[-1], write=True)
    var_name = p[1]
    expr_code, expr_type = p[3]
    var_type, _ = find_variable(var_name)
    
    if is_local_scope() and var_name not in symbol_table[scope_stack[-1]]:
        globals_modified_in_subprogram[scope_stack[-1]].add(var_name)

    if var_type != 'UNKNOWN' and expr_type != 'UNKNOWN':
        if not check_type_compatibility(var_type, expr_type):
            error_msg = f"Type mismatch: Cannot assign {expr_type} to {var_name} ({var_type})"
            from compiler.lexer import find_column
            parser_errors.append({
                "line": p.lineno(1),
                "column": 0,
                "message": error_msg,
                "type": "Semantic Error"
            })
            
    if var_type.startswith("FICHIER:"):
        file_error(p, "Un fichier ne se copie pas. Utilisez Ouvrir ou passez-le en paramètre.")
    check_allocation_semantic(p, var_name, expr_code, is_array_access=False)
            
    is_var_param = ('current_subprogram_var_params' in globals() and 
                    current_subprogram_var_params is not None and 
                    var_name in current_subprogram_var_params)
    
    if is_var_param and var_type in record_types:
        p[0] = f"{get_indent()}{var_name}.update(_algo_copy({expr_code}))"
    elif is_var_param and var_type.startswith(("MATRICE_", "TABLEAU_")):
        p[0] = f"{get_indent()}{var_name}[:] = _algo_copy({expr_code})"
    elif is_var_param:
        val_expr = f"_b_int({expr_code})" if var_type.upper() == 'ENTIER' else f"{expr_code}"
        p[0] = f"{get_indent()}if hasattr({var_name}, '_set'):\n{get_indent()}    {var_name}._set({val_expr})\n{get_indent()}else:\n{get_indent()}    {var_name} = {val_expr}"
    elif var_type.upper() == 'REEL' and expr_type.upper() == 'ENTIER':
        p[0] = f"{get_indent()}{var_name} = _b_float({expr_code})"
    elif var_type in record_types or var_type.startswith(('TABLEAU_', 'MATRICE_')):
        p[0] = f"{get_indent()}{var_name} = _algo_copy({expr_code})"
    elif var_type.upper() == 'ENTIER':
        p[0] = f"{get_indent()}{var_name} = _b_int({expr_code})"
    else:
        p[0] = f"{get_indent()}{var_name} = {expr_code}"
    
    # Special handling for fixed strings to preserve list reference and enforce size
    if var_type == 'CHAINE':
         # ... existing handling ...
         if '._get_string()' in expr_code:
             raw_expr = expr_code.split(')._get_string()')[0]
             if raw_expr.startswith('(('): raw_expr = raw_expr[2:]
             elif raw_expr.startswith('('): raw_expr = raw_expr[1:]
             p[0] = f"{get_indent()}{var_name} = _algo_assign_fixed_string({var_name}, {raw_expr})"
         elif expr_code.endswith(')._get()'):
             raw_expr = expr_code[:-len(')._get()')]
             if raw_expr.startswith('('): raw_expr = raw_expr[1:]
             p[0] = f"{get_indent()}{var_name} = _algo_assign_fixed_string({var_name}, {raw_expr})"
         else:
             p[0] = f"{get_indent()}{var_name} = _algo_assign_fixed_string({var_name}, {expr_code})"
    elif 'POINTEUR' in var_type.upper() or var_type.startswith('^'):
         ns = "locals()" if is_local_scope() else "globals()"
         
         if '_algo_allouer(' in expr_code:
             # Inject element_size into the call even if embedded in complex expression
             base_t = var_type.replace('POINTEUR_', '', 1).replace('^', '', 1)
             stride = mem_alloc.get_type_size(base_t)
             import re
             # Match _algo_allouer(size) and append element_size=stride. Handles one level of balanced parens.
             expr_code = re.sub(r"(_algo_allouer\((?:[^()]|\([^()]*\))+)\)", rf"\1, element_size={stride})", expr_code)
         
         if expr_type.startswith('TABLEAU_') or expr_type == 'CHAINE':
             # Array decay: assign array to pointer directly
             p[0] = f"{get_indent()}{var_name}._assign(Pointer(\"{expr_code}\", {ns}, index=0, base_var={expr_code}))"
         else:
             # Regular assignment: evaluate expression and mutate the existing pointer object via _assign
             p[0] = f"{get_indent()}_tmp_{var_name} = {expr_code}\n{get_indent()}{var_name}._assign(Pointer(\"{var_name}_ptr_src\", {ns}, index=0, base_var=_tmp_{var_name}) if isinstance(_tmp_{var_name}, list) and not hasattr(_tmp_{var_name}, '_get_target_container') else _tmp_{var_name})"
    p[0] += mark_written(var_name)

def p_statement_assign_pointer_deref(p):
    '''statement : expression CARET ASSIGN expression SEMICOLON'''
    ptr_code, _ = p[1]
    expr_code, _ = p[4]

    # Assign to the dereferenced pointer (ptr^ := value or (T + i)^ := value)
    p[0] = f"{get_indent()}({ptr_code})._set({expr_code})"

# Redundant rules removed (consolidated into p_statement_assign_field)

def p_statement_liberer(p):
    '''statement : LIBERER LPAREN expression RPAREN SEMICOLON'''
    p[0] = f"{get_indent()}_algo_liberer({p[3][0]})"

def p_statement_io_write(p):
    '''statement : ECRIRE LPAREN expression_list RPAREN SEMICOLON'''
    args = p[3]
    first, file_type = args[0]
    if file_type.startswith("FICHIER:"):
        if len(args) < 2:
            file_error(p, "Ecrire(f, valeur) attend une valeur à écrire.")
        lines = []
        for value, raw in args[1:]:
            t = io_type(value, raw)
            check_transfer(p, file_type, t)
            lines.append(f"{get_indent()}{first}.write({t!r}, {value})")
        p[0] = "\n".join(lines)
    else:
        p[0] = f"{get_indent()}_algo_ecrire({', '.join(x for x, _ in args)})"

def index_code(p, i):
    code, kind = p[i]
    if kind.upper() not in ("ENTIER", "ENTIER_TYPE", "UNKNOWN"):
        checks.error(site(p, i), "E3.indice", "Un indice doit être un entier.")
    if code.startswith("-(") and code.endswith(")") and code[2:-1].isdigit() and int(code[2:-1]) > 0:
        checks.error(site(p, i), "E3.indice", "Les indices commencent à zéro.")
    return f"_algo_index({code})"


def check_element(p, idx, expected, actual):
    if not check_type_compatibility(expected, actual):
        from compiler.debugger import format_declared_type
        checks.error(site(p, idx), "E3.element",
                     f"Élément de type {format_declared_type(expected)} attendu, reçu en {format_declared_type(actual)}.")


def p_id_list(p):
    '''id_list : id_or_array_access
               | id_or_array_access COMMA id_list'''
    if len(p) == 2:
        p[0] = [p[1]]
    else:
        p[0] = [p[1]] + p[3]

def p_id_or_array_access(p):
    '''id_or_array_access : ID
                          | id_or_array_access DOT ID
                          | id_or_array_access LBRACKET expression RBRACKET
                          | id_or_array_access CARET'''
    if len(p) == 2:
        checks.use(p, scope_stack[-1], write=True)
        var_name = p[1]
        var_type, _ = find_variable(var_name)
        p[0] = (var_name, var_type)
    elif p[2] == '.':
        base_code, base_type = p[1]
        field_name = p[3]
        field_type = 'UNKNOWN'
        if base_type in record_types:
            field_type = record_types[base_type].get(field_name, 'UNKNOWN')
        
        # If base was a dereference, we need to call _get() in Python
        if base_code.endswith('._DEREF'):
            base_code = f"({base_code[:-7]})._get()"
            
        p[0] = (f"{base_code}['{field_name}']", field_type)
    elif p[2] == '[':
        base_code, base_type = p[1]
        idx_code = index_code(p, 3)
        elem_type = 'UNKNOWN'
        if base_type.startswith('MATRICE_'):
            parts = base_type.split('_')
            if len(parts) >= 4:
                t_name = '_'.join(parts[1:-2])
            else:
                t_name = base_type.replace('MATRICE_', '')
            elem_type = f"TABLEAU_{t_name}"
        elif base_type.startswith('TABLEAU_'):
            elem_type = _extract_array_element_type(base_type)
            if elem_type.upper() in ('CHAINE', 'CHAINE_TYPE'):
                elem_type = 'CARACTERE' # Indexing a string within an array returns a char
        elif base_type.upper() in ('CHAINE', 'CHAINE_TYPE'):
            elem_type = 'CARACTERE' # String index returns Character
        
        if base_code.endswith('._DEREF'):
            base_code = f"({base_code[:-7]})._get()"
            
        p[0] = (f"{base_code}[{idx_code}]", elem_type)
    else: # CARET
        base_code, base_type = p[1]
        # Resolve the type being pointed to
        if base_type.startswith('POINTEUR_'):
            elem_type = base_type[9:]
        elif base_type.startswith('^'):
            elem_type = base_type[1:]
        else:
            elem_type = 'UNKNOWN'
            
        if base_code.endswith('._DEREF'):
            base_code = f"({base_code[:-7]})._get()"
            
        # We append a marker to indicate this needs ._set() if used in LIRE
        p[0] = (f"{base_code}._DEREF", elem_type)

def p_statement_io_read(p):
    '''statement : LIRE LPAREN id_list RPAREN SEMICOLON'''
    indent = get_indent()
    vars = p[3]
    handle, kind = vars[0]
    binary = kind.startswith("FICHIER:")
    if binary:
        vars = vars[1:]
        if not vars:
            file_error(p, "Lire(f, variable) attend une destination.")
    code_blocks = []
    
    for py_code, var_type in vars:
        # Extract base variable name for global tracking
        import re
        m = re.match(r'([a-zA-Z_][a-zA-Z0-9_]*)', py_code)
        if m:
            base_name = m.group(1)
            if is_local_scope() and base_name not in symbol_table[scope_stack[-1]]:
                if scope_stack[-1] not in globals_modified_in_subprogram:
                    globals_modified_in_subprogram[scope_stack[-1]] = set()
                globals_modified_in_subprogram[scope_stack[-1]].add(base_name)
        
        if binary:
            t = io_type(py_code, var_type)
            check_transfer(p, kind, t, reading=True)
            if find_variable(py_code)[1] in constants:
                file_error(p, "Lecture impossible dans une constante.")
            if scalar_reference(py_code, var_type):
                assign = f"{py_code}._set(_algo_value)"
            elif py_code.endswith('._DEREF'):
                assign = f"{py_code[:-7]}._set(_algo_value)"
            elif t.startswith('POINTEUR_') and py_code.isidentifier():
                assign = f"{py_code}._assign(_algo_value)"
            elif py_code in current_subprogram_var_params and t in record_types:
                assign = f"{py_code}.update(_algo_value)"
            elif t.startswith(('TABLEAU_', 'MATRICE_')) and py_code.isidentifier():
                assign = f"{py_code}[:] = _algo_value"
            else:
                assign = f"{py_code} = _algo_value"
            code_blocks.append(f"{indent}with {handle}.read({t!r}) as _algo_value:\n{indent}    {assign}" + mark_written(py_code))
            continue
        type_str = f"'{var_type}'"
        
        if scalar_reference(py_code, var_type) or py_code.endswith('._DEREF'):
            target = py_code[:-7] if py_code.endswith('._DEREF') else py_code
            block = f"{indent}{target}._set(_algo_read_typed({target}._get(), _algo_read(), {type_str}))"
        else:
            block = f"{indent}{py_code} = _algo_read_typed({py_code}, _algo_read(), {type_str})"
        code_blocks.append(block + mark_written(py_code))
        
    p[0] = "\n".join(code_blocks)

def p_indent_inc(p):
    '''indent_inc :'''
    increase_indent()

def p_indent_dec(p):
    '''indent_dec :'''
    decrease_indent()

def p_statement_if_complete(p):
    '''statement : SI condition ALORS indent_inc statements indent_dec FSI
                 | SI condition ALORS indent_inc statements indent_dec FIN SI
                 | SI condition ALORS indent_inc statements indent_dec FSI SEMICOLON
                 | SI condition ALORS indent_inc statements indent_dec FIN SI SEMICOLON'''
    # stats is always at index 5
    p[0] = f"{get_indent()}if {p[2]}:\n{p[5]}"

def p_statement_if_else(p):
    '''statement : SI condition ALORS indent_inc statements indent_dec SINON indent_inc statements indent_dec FSI
                 | SI condition ALORS indent_inc statements indent_dec SINON indent_inc statements indent_dec FIN SI
                 | SI condition ALORS indent_inc statements indent_dec SINON indent_inc statements indent_dec FSI SEMICOLON
                 | SI condition ALORS indent_inc statements indent_dec SINON indent_inc statements indent_dec FIN SI SEMICOLON'''
    p[0] = f"{get_indent()}if {p[2]}:\n{p[5]}\n{get_indent()}else:\n{p[9]}"

def p_statement_while(p):
    '''statement : TANT_QUE QUE condition FAIRE indent_inc statements indent_dec FIN TANT_QUE QUE
                 | TANT_QUE QUE condition FAIRE indent_inc statements indent_dec FIN TANT_QUE
                 | TANT_QUE QUE condition FAIRE indent_inc statements indent_dec FIN_TANT_QUE
                 | TANT_QUE condition FAIRE indent_inc statements indent_dec FIN_TANT_QUE
                 | TANT_QUE QUE condition FAIRE indent_inc statements indent_dec FIN TANT_QUE QUE SEMICOLON
                 | TANT_QUE QUE condition FAIRE indent_inc statements indent_dec FIN TANT_QUE SEMICOLON
                 | TANT_QUE QUE condition FAIRE indent_inc statements indent_dec FIN_TANT_QUE SEMICOLON
                 | TANT_QUE condition FAIRE indent_inc statements indent_dec FIN_TANT_QUE SEMICOLON'''
    # Rule 1: TANT_QUE (1) QUE (2) condition (3) FAIRE (4) indent_inc (5) statements (6) ...
    # Rule 4: TANT_QUE (1) condition (2) FAIRE (3) indent_inc (4) statements (5) ...
    
    if str(p[2]).lower() == 'que':
        cond = p[3]
        stats = p[6]
    else:
        cond = p[2]
        stats = p[5]
        
    p[0] = f"{get_indent()}while {cond}:\n{stats}"

def p_statement_for(p):
    '''statement : POUR ID ASSIGN expression ID expression FAIRE indent_inc statements indent_dec FIN POUR
                 | POUR ID ASSIGN expression ID expression FAIRE indent_inc statements indent_dec FIN_POUR
                 | POUR ID ASSIGN expression ID expression FAIRE indent_inc statements indent_dec FIN POUR SEMICOLON
                 | POUR ID ASSIGN expression ID expression FAIRE indent_inc statements indent_dec FIN_POUR SEMICOLON'''
    checks.use(p, scope_stack[-1], 2, write=True)
    if p[5].lower() != 'a':
        from compiler.lexer import find_column
        parser_errors.append({
            "line": p.lineno(5),
            "column": 0,
            "message": f"Expected 'a' in Pour loop, got '{p[5]}'",
            "type": "Syntax Error",
            "error_code": "E2.3"
        })
    start_expr = p[4][0]
    end_expr = p[6][0]
    if is_local_scope() and p[2] not in get_current_scope():
        globals_modified_in_subprogram[scope_stack[-1]].add(p[2])
    counter = p[2]
    kind, _ = find_variable(counter)
    if any(t.upper() not in ("ENTIER", "UNKNOWN") for t in (kind, p[4][1], p[6][1])):
        checks.error(site(p, 2), "E3.entiers", "Le compteur et les bornes de Pour doivent être entiers.")
    if scalar_reference(counter, kind):
        counter = "_algo_for_" + p[2]
        flag = f"{p[2]}._set({counter})"
    else:
        flag = mark_written(p[2])[2:] or "pass"
    p[0] = f"{get_indent()}for {counter} in _b_range(_b_int({start_expr}), _b_int({end_expr}) + 1):\n{get_indent()}    {flag}\n{p[9]}"

def p_condition(p):
    '''condition : expression'''
    p[0] = p[1][0]

def p_statement_repeat(p):
    '''statement : REPETER indent_inc statements indent_dec JUSQUA condition
                 | REPETER indent_inc statements indent_dec JUSQUA condition SEMICOLON'''
    mark = f"  # @algo {p.lineno(5)}" if p.parser.debug_lines else ""
    p[0] = f"{get_indent()}while True:\n{p[3]}\n{get_indent()}    if {p[6]}:{mark}\n{get_indent()}        break"

def p_expression_binop(p):
    '''expression : expression PLUS expression
                  | expression MINUS expression
                  | expression TIMES expression
                  | expression DIVIDE expression
                  | expression MOD expression
                  | expression DIV expression
                  | expression EQUALS expression
                  | expression NEQUALS expression
                  | expression LT expression
                  | expression LE expression
                  | expression GT expression
                  | expression GE expression
                  | expression AND expression
                  | expression OR expression
                  | LPAREN expression RPAREN'''
    
    if len(p) == 4 and p[1] == '(':
         # Parentheses group
         p[0] = (f"({p[2][0]})", p[2][1])
         return

    op = p[2]
    code1, type1 = p[1]
    code2, type2 = p[3]
    
    res_type = 'UNKNOWN'
    
    # Check for pointer arithmetic: ptr + int or ptr - int
    # Also handle array + int (decay array to pointer)
    is_ptr_op = 'POINTEUR' in str(type1) or 'POINTEUR' in str(type2)
    is_array_op = 'TABLEAU' in str(type1) or 'TABLEAU' in str(type2)
    
    if (is_ptr_op or is_array_op) and op in ['+', '-']:
        ns_str = "locals()" if is_local_scope() else "globals()"
        # If array, convert to pointer for arithmetic
        if 'TABLEAU' in str(type1):
            var_name = code1
            elem_t = _extract_array_element_type(type1)
            code1 = f"Pointer(\"{var_name}\", {ns_str}, index=0, base_var={var_name})"
            type1 = f'POINTEUR_{elem_t}'

        if 'TABLEAU' in str(type2):
            var_name = code2
            elem_t = _extract_array_element_type(type2)
            code2 = f"Pointer(\"{var_name}\", {ns_str}, index=0, base_var={var_name})"
            type2 = f'POINTEUR_{elem_t}'

        if op == '-' and 'POINTEUR' in str(type1) and 'POINTEUR' in str(type2):
            p[0] = (f"({code1} - {code2})", 'ENTIER')
            return

        p[0] = (f"{code1} {op} {code2}", type1 if 'POINTEUR' in str(type1) else type2)
        return

    if op.lower() in ['+', '-', '*', '/', 'mod', 'div']:
        left, right = type1.upper(), type2.upper()
        if left in ('ENTIER', 'REEL') and right in ('ENTIER', 'REEL'):
            if op.lower() in ('mod', 'div') and 'REEL' in (left, right):
                checks.error(site(p, 2), "E3.entiers", f"« {op} » attend deux entiers.")
            res_type = 'REEL' if op == '/' or 'REEL' in (left, right) else 'ENTIER'
        elif 'UNKNOWN' not in (left, right) and not (op == '+' and any(
                'CHAINE' in t or 'CARACTERE' in t for t in (left, right))):
            checks.error(site(p, 2), "E3.calcul", f"Opération « {op} » impossible pour ces types.")
    elif op.lower() in ['=', '<>', '<', '<=', '>', '>=', 'et', 'ou', 'non']:
        res_type = 'BOOLEEN'

    op_lower = op.lower()
    if op_lower == '=': op = '=='
    if op_lower == '<>': op = '!='
    if op_lower == 'et': op = 'and'
    if op_lower == 'ou': op = 'or'
    if op_lower == 'mod': op = '%'
    if op_lower == 'div': op = '//'
    
    if op == '+' and ('CHAINE' in str(type1).upper() or 'CHAINE' in str(type2).upper() or 'CARACTERE' in str(type1).upper() or 'CARACTERE' in str(type2).upper()):
        p[0] = (f"_algo_concat({code1}, {code2})", 'CHAINE')
        return

    if op in ['==', '!=', '<', '<=', '>', '>='] and (
        'CHAINE' in str(type1).upper() or 'CHAINE' in str(type2).upper() or
        'CARACTERE' in str(type1).upper() or 'CARACTERE' in str(type2).upper()
    ) and not ('POINTEUR' in str(type1).upper() or 'POINTEUR' in str(type2).upper()):
        p[0] = (f"(_algo_to_string({code1}) {op} _algo_to_string({code2}))", 'BOOLEEN')
        return

    p[0] = (f"{code1} {op} {code2}", res_type)

def p_expression_unary(p):
    '''expression : NOT expression'''
    p[0] = (f"not ({p[2][0]})", 'BOOLEEN')

def p_expression_unary_minus(p):
    '''expression : MINUS expression %prec UMINUS'''
    p[0] = (f"-({p[2][0]})", p[2][1])

def p_expression_number(p):
    '''expression : NUMBER'''
    val = p[1]
    if isinstance(val, float):
        p[0] = (str(val), 'REEL')
    else:
        p[0] = (str(val), 'ENTIER')

def scalar_reference(name, data_type):
    return (name in current_subprogram_var_params and
            data_type.upper() in ("ENTIER", "REEL", "BOOLEEN", "CARACTERE"))


def p_expression_id(p):
    '''expression : ID'''
    checks.use(p, scope_stack[-1])
    var_name = p[1]
    var_type, _ = find_variable(var_name)
    # Read the value of a scalar Var parameter, keeping the reference for writes.
    value = f"{var_name}._get()" if scalar_reference(var_name, var_type) else var_name
    p[0] = (value, var_type)

def p_expression_string(p):
    '''expression : STRING_LITERAL'''
    p[0] = (repr(p[1]), 'CHAINE')

def p_expression_char(p):
    '''expression : CHAR_LITERAL'''
    p[0] = (repr(p[1]), 'CARACTERE_TYPE')

def p_expression_bool(p):
    '''expression : VRAI
                  | FAUX'''
    code = 'True' if p[1].lower() == 'vrai' else 'False'
    p[0] = (code, 'BOOLEEN_TYPE')

def p_expression_nil(p):
    '''expression : NIL'''
    p[0] = ('None', 'POINTEUR')

def p_expression_address(p):
    '''expression : AMPERSAND ID'''
    checks.use(p, scope_stack[-1], 2, write=True)
    var_name = p[2]
    var_type, _ = find_variable(var_name)
    p[0] = (address_of(var_name), f"POINTEUR_{var_type}")

def p_expression_address_array(p):
    '''expression : AMPERSAND ID LBRACKET expression RBRACKET'''
    checks.use(p, scope_stack[-1], 2, write=True)
    var_name = p[2]
    idx_code = index_code(p, 4)
    var_type, _ = find_variable(var_name)
    elem_type = 'UNKNOWN'
    if var_type.upper().startswith('POINTEUR_'):
        elem_type = var_type[9:]
    elif var_type.startswith('TABLEAU_'):
        elem_type = _extract_array_element_type(var_type)
    elif var_type == 'CHAINE':
        elem_type = 'CARACTERE_TYPE'
    ns = "locals()" if is_local_scope() else "globals()"
    alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
    if var_type.upper().startswith('POINTEUR_'):
        p[0] = (f"({var_name} + {idx_code} if _b_isinstance({var_name}, Pointer) else Pointer(\"{var_name}\", {ns}, index={idx_code}, base_var={var_name}, alloc_name=\"{alloc_name}\"))", f"POINTEUR_{elem_type}")
    else:
        p[0] = (f"Pointer(\"{var_name}\", {ns}, index={idx_code}, base_var={var_name}, alloc_name=\"{alloc_name}\")", f"POINTEUR_{elem_type}")

def p_expression_address_matrix(p):
    '''expression : AMPERSAND ID LBRACKET expression RBRACKET LBRACKET expression RBRACKET'''
    checks.use(p, scope_stack[-1], 2, write=True)
    var_name = p[2]
    idx1 = index_code(p, 4)
    idx2 = index_code(p, 7)
    var_type, _ = find_variable(var_name)
    elem_type = 'UNKNOWN'
    if var_type.startswith('MATRICE_'):
        elem_type = '_'.join(var_type.split('_')[1:-2])
    ns = "locals()" if is_local_scope() else "globals()"
    alloc_name = f"{scope_stack[-1]}.{var_name}" if is_local_scope() else var_name
    # To point to mat[i][j], the base_var is the specific row, index is j
    p[0] = (f"Pointer(\"{var_name}_row_\" + str({idx1}), {ns}, index={idx2}, base_var={var_name}[{idx1}], alloc_name=\"{alloc_name}\")", f"POINTEUR_{elem_type}")

def p_expression_dereference(p):
    '''expression : expression CARET'''
    expr_code, expr_type = p[1]
    
    # Get the value from the pointer (postfix notation: ptr^)
    if expr_type.upper().startswith('POINTEUR') or expr_type == 'UNKNOWN':
        base_type = expr_type.replace('POINTEUR_', '', 1).replace('^', '', 1) if expr_type.upper().startswith('POINTEUR') else 'UNKNOWN'
        
        # If pointing to a string/character array, dereferencing should return the string 
        # (until null terminator) instead of just the first char.
        if base_type.upper() in ('CHAINE', 'CHAINE_TYPE', 'CARACTERE', 'CARACTERE_TYPE', 'POINTEUR_CHAINE'):
             p[0] = (f'(({expr_code})._get_string() if hasattr({expr_code}, "_get_string") else ({expr_code})._get())', base_type.upper())
        else:
             p[0] = (f'({expr_code})._get()', base_type)
    else:
        p[0] = (f'({expr_code})._get()', 'UNKNOWN')


def p_expression_len(p):
    '''expression : LONGUEUR LPAREN expression RPAREN'''
    p[0] = (f"_algo_longueur({p[3][0]})", 'ENTIER')

def p_expression_ascii(p):
    '''expression : ASCII LPAREN expression RPAREN'''
    p[0] = (f"ord({p[3][0]})", 'ENTIER')

def p_expression_allouer(p):
    '''expression : ALLOUER LPAREN expression RPAREN'''
    size_code, _ = p[3]
    # Detect allouer(taille(RecordTypeName)) at parse time and return a dict-backed Pointer
    import re
    m = re.match(r"_algo_taille\('([^']+)'\)", size_code.strip())
    if m:
        type_name = m.group(1)
        if type_name in record_types:
            # Build the initialised dict inline so the Pointer wraps a real record dict
            init_expr = _build_record_init(type_name)
            p[0] = (f"_algo_allouer_record({init_expr})", f"POINTEUR_{type_name}")
            return
    p[0] = (f"_algo_allouer({size_code})", 'ALLOUER_CALL')

def p_expression_taille(p):
    '''expression : TAILLE LPAREN type RPAREN'''
    name = p[3]
    t, _ = find_variable(name)
    if t != "UNKNOWN" and checks.types and checks.types[-1][0] == site(p, 3):
        checks.types.pop()  # Taille also accepts a declared variable.
    if t.startswith("FICHIER:"):
        p[0] = (f"{name}.length()", "ENTIER")
    elif t != "UNKNOWN":
        p[0] = (f"_algo_files.codec.measure({io_type(name, t)!r}, {name})", "ENTIER")
    else:
        p[0] = (f"_algo_taille('{name}')", 'ENTIER')

def p_expression_concat(p):
    '''expression : CONCAT LPAREN expression_list RPAREN'''
    args = ", ".join(x for x, _ in p[3])
    p[0] = (f"_algo_concat({args})", 'CHAINE')

def p_expression_list(p):
    '''expression_list : expression
                       | expression COMMA expression_list'''
    p[0] = [p[1]] if len(p) == 2 else [p[1]] + p[3]

def p_value(p):
    '''value : NUMBER
             | MINUS NUMBER
             | PLUS NUMBER
             | STRING_LITERAL
             | CHAR_LITERAL
             | VRAI
             | FAUX'''
    if len(p) == 3:
        sign = p[1]
        val = p[2]
        num_str = f"{sign}{val}"
        num_type = 'REEL' if isinstance(val, float) else 'ENTIER'
        p[0] = (num_str, num_type)
    else:
        p[0] = str(p[1])
        val = p[1]
        token_type = p.slice[1].type
        if token_type == 'NUMBER':
            p[0] = (str(val), 'REEL' if isinstance(val, float) else 'ENTIER')
        elif token_type == 'CHAR_LITERAL':
            p[0] = (repr(val), 'CARACTERE_TYPE')
        elif token_type == 'STRING_LITERAL':
            p[0] = (repr(val), 'CHAINE')
        elif token_type == 'VRAI' or (isinstance(val, str) and val.lower() == 'vrai'):
            p[0] = ('True', 'BOOLEEN')
        elif token_type == 'FAUX' or (isinstance(val, str) and val.lower() == 'faux'):
            p[0] = ('False', 'BOOLEEN')
        else:
            p[0] = (str(val), 'UNKNOWN')

def p_expression_array_access(p):
    '''expression : expression LBRACKET expression RBRACKET'''
    base_code, base_type = p[1]
    idx_code = index_code(p, 3)
    elem_type = 'UNKNOWN'
    if not base_type.startswith(("TABLEAU_", "MATRICE_", "POINTEUR_")) and base_type.upper() not in ("CHAINE", "UNKNOWN"):
        checks.error(site(p, 2), "E3.indice", "Cette valeur ne possède pas d’indice.")
    if base_type.startswith('TABLEAU_'):
        elem_type = _extract_array_element_type(base_type)
        p[0] = (f"{base_code}[{idx_code}]", elem_type)
    elif base_type.upper().startswith('MATRICE_CHAINE'):
        elem_type = 'CHAINE'
        p[0] = (f"{base_code}[{idx_code}]", elem_type)
    elif base_type == 'CHAINE':
        elem_type = 'CARACTERE_TYPE'
        p[0] = (f"_algo_get_char({base_code}, {idx_code})", elem_type)
    elif base_type.upper().startswith('POINTEUR_'):
        elem_type = base_type[9:]
        p[0] = (f"{base_code}[{idx_code}]", elem_type)
    else:
        # Fallback for unknown types or pointers used as arrays (decay)
        p[0] = (f"{base_code}[{idx_code}]", elem_type)

def p_expression_matrix_access(p):
    '''expression : expression LBRACKET expression RBRACKET LBRACKET expression RBRACKET'''
    base_code, mat_type = p[1]
    idx1 = index_code(p, 3)
    idx2 = index_code(p, 6)
    elem_type = 'UNKNOWN'
    if mat_type.upper().startswith('MATRICE_CHAINE'):
        elem_type = 'CARACTERE_TYPE'
        p[0] = (f"_algo_get_char({base_code}[{idx1}], {idx2})", elem_type)
    elif mat_type.startswith('MATRICE_'):
        parts = mat_type.split('_')
        if len(parts) >= 4:
            elem_type = '_'.join(parts[1:-2])
        else:
            elem_type = mat_type.replace('MATRICE_', '')
        p[0] = (f"{base_code}[{idx1}][{idx2}]", elem_type)
    else:
        p[0] = (f"{base_code}[{idx1}][{idx2}]", elem_type)

def p_statement_assign_array(p):
    '''statement : expression LBRACKET expression RBRACKET ASSIGN expression SEMICOLON'''
    base_code, var_type = p[1]
    idx_code = index_code(p, 3)
    val_code = p[6][0]
    val_type = p[6][1]
    
    if var_type.startswith("MATRICE_") and not var_type.upper().startswith("MATRICE_CHAINE_"):
        checks.error(site(p, 2), "E3.indice", "Précisez les deux indices de la matrice.")
    elif not var_type.startswith(("TABLEAU_", "MATRICE_", "POINTEUR_")) and var_type.upper() not in ("CHAINE", "UNKNOWN"):
        checks.error(site(p, 2), "E3.indice", "Cette valeur ne possède pas d’indice.")
    if var_type.startswith('TABLEAU_'):
        check_element(p, 6, _extract_array_element_type(var_type), val_type)
    elif var_type.upper() == 'CHAINE' and val_type != 'CHAINE':
        check_element(p, 6, 'CARACTERE', val_type)
    # Allocation checks also apply to dynamic arrays.
    var_name = base_code if base_code.isidentifier() else "expression"
    
    check_allocation_semantic(p, var_name, val_code, is_array_access=True)

    if '_algo_allouer(' in val_code:
        # Inject element_size into the call
        base_t = var_type.replace('POINTEUR_', '', 1).replace('^', '', 1)
        if base_t.startswith('POINTEUR_'): base_t = base_t[9:]
        elif base_t.startswith('^'): base_t = base_t[1:]
        stride = mem_alloc.get_type_size(base_t)
        import re
        val_code = re.sub(r"(_algo_allouer\((?:[^()]|\([^()]*\))+)\)", rf"\1, element_size={stride})", val_code)

    if var_type.upper() in ['CHAINE', 'CHAINE_TYPE']:
        if val_type == 'CHAINE':
            parser_errors.append({
                "line": p.lineno(1),
                "column": 0,
                "message": f"Type error: Array element attend un Caractere, pas une Chaine.",
                "type": "Semantic Error",
                "error_code": "E3.3"
            })
        p[0] = f"{get_indent()}{base_code} = _algo_set_char({base_code}, {idx_code}, {val_code})"
    elif var_type.upper().startswith('MATRICE_CHAINE'):
        p[0] = f"{get_indent()}_algo_assign_fixed_string({base_code}[{idx_code}], {val_code})"
    elif 'POINTEUR_POINTEUR_CARACTERE' in var_type.upper() or 'POINTEUR_POINTEUR_CARACTERE_TYPE' in var_type.upper():
        if val_type in ('CHAINE', 'CHAINE_TYPE'):
            p[0] = f"{get_indent()}_algo_assign_fixed_string({base_code}[{idx_code}], {val_code})"
        else:
            p[0] = f"{get_indent()}{base_code}[{idx_code}] = ({val_code})._clone() if hasattr({val_code}, '_clone') else {val_code}"
    else:
        p[0] = f"{get_indent()}_tmp_val = {val_code}\n{get_indent()}{base_code}[{idx_code}] = _algo_copy(_tmp_val)"
    p[0] += mark_written(base_code)

def p_statement_assign_matrix(p):
    '''statement : expression LBRACKET expression RBRACKET LBRACKET expression RBRACKET ASSIGN expression SEMICOLON'''
    base_code, mat_type = p[1]
    idx1, idx2, val = index_code(p, 3), index_code(p, 6), p[9][0]
    val_type = p[9][1]
    if mat_type.startswith("MATRICE_"):
        element = "_".join(mat_type.split("_")[1:-2])
        check_element(p, 9, "CARACTERE" if element.upper() == "CHAINE" else element, val_type)
    mat_type = mat_type.upper()
    if mat_type.startswith('MATRICE_CHAINE'):
        if val_type in ('CHAINE', 'CHAINE_TYPE'):
            parser_errors.append({
                "line": p.lineno(1),
                "column": 0,
                "message": f"Erreur: element attend un Caractere, pas une Chaine.",
                "type": "Semantic Error",
                "error_code": "E3.3"
            })
            p[0] = f"{get_indent()}pass"
        else:
            p[0] = f"{get_indent()}_algo_set_char({base_code}[{idx1}], {idx2}, {val})"

    elif 'POINTEUR_POINTEUR_CARACTERE' in mat_type:
        if val_type in ('CHAINE', 'CHAINE_TYPE'):
            parser_errors.append({
                "line": p.lineno(1),
                "column": 0,
                "message": f"Erreur: element attend un Caractere, pas une Chaine.",
                "type": "Semantic Error",
                "error_code": "E3.3"
            })
            p[0] = f"{get_indent()}pass"
        else:
            p[0] = f"{get_indent()}_algo_set_char({base_code}[{idx1}], {idx2}, {val})"
    else:
        p[0] = f"{get_indent()}_tmp_val = {val}\n{get_indent()}{base_code}[{idx1}][{idx2}] = _algo_copy(_tmp_val)"
    p[0] += mark_written(base_code)

# Error tracking
parser_errors = []

def p_error(p):
    if p:
        error_msg = f"Syntax error at '{p.value}'"
        from compiler.lexer import find_column
        col = find_column(p.lexer.lexdata, p)
        parser_errors.append({
            "line": p.lineno,
            "column": col,
            "message": error_msg,
            "type": "Syntax Error",
            "error_code": "E2.1"
        })
    else:
        parser_errors.append({
            "line": 0,
            "column": 0,
            "message": "Syntax error at EOF",
            "type": "Syntax Error",
            "error_code": "E2.2"
        })

def p_var_definition_error(p):
    '''var_definition : var_list error'''
    error_msg = f"Missing semicolon or invalid syntax after variable definition"
    from compiler.lexer import find_column
    col = find_column(p.lexer.lexdata, p.slice[2])
    parser_errors.append({
        "line": p.lineno(2),
        "column": col,
        "message": error_msg,
        "type": "Syntax Error",
        "error_code": "E2.4"
    })
    # Try to return valid code part so parsing continues
    # p[1] is (code, type)
    if isinstance(p[1], tuple):
         p[0] = f"{p[1][0]}\n"
    else:
         p[0] = ""

def p_statement_error(p):
    '''statement : error SEMICOLON'''
    error_msg = f"Syntax error in statement"
    from compiler.lexer import find_column
    col = find_column(p.lexer.lexdata, p.slice[1])
    parser_errors.append({
        "line": p.lineno(1),
        "column": col,
        "message": error_msg,
        "type": "Syntax Error",
        "error_code": "E2.4"
    })
    p[0] = ""


# Build the parser
parser = yacc.yacc(debug=False, write_tables=False)

def compile_algo(code, *, debug_lines=False, _prototypes=None):
    global indent_level, symbol_table, scope_stack, parser_errors, current_subprogram_type, function_return_types, subprogram_var_param_indices, current_subprogram_var_params
    indent_level = 0
    symbol_table = {'global': {}}
    scope_stack = ['global']
    function_return_types = {}
    subprogram_var_param_indices = {}
    current_subprogram_type = None
    current_subprogram_var_params = set()
    parser_errors = []
    constants.clear()
    globals_modified_in_subprogram.clear()
    record_types.clear()   # Reset record type registry for each new compilation
    
    # Reset memory allocator for new compilation
    mem_alloc.__init__()
    
    from compiler.lexer import lexer, clear_lexer_errors, get_lexer_errors
    clear_lexer_errors()
    lexer.lineno = 1
    global checks
    checks = Checks(_prototypes)
    if _prototypes:
        for name, (_, refs, result) in _prototypes.items():
            subprogram_var_param_indices[name] = refs
            if result:
                function_return_types[name] = result

    try:
        # Check blanks before parsing so even a missing operator has a useful
        # diagnostic. Use the lexer to skip markers in strings and comments.
        if "__" in code:
            import re
            from compiler.lexer import find_column
            lexer.input(code)
            blanks = []
            for token in lexer:
                if token.type == "ID" and re.fullmatch(r"__[0-9]+__", token.value):
                    blanks.append({"line": token.lineno, "column": find_column(code, token),
                                   "message": f"Complétez la zone {token.value} avant l’exécution.",
                                   "type": "Exercice", "error_code": "E2.exercice"})
            clear_lexer_errors()
            lexer.lineno = 1
            if blanks:
                return None, blanks
        parser.debug_lines = debug_lines
        result = parser.parse(code, lexer=lexer, tracking=True)
    except Exception as e:
        return None, [{"line": 0, "column": 0, "message": str(e), "type": "Critical Error"}]
    
    all_errors = get_lexer_errors() + parser_errors
    # A later declaration can change how an earlier call passes a Var argument.
    # Rebuild only programs containing such forward calls, never more than once.
    if not all_errors and _prototypes is None and checks.forwards.intersection(checks.signatures):
        return compile_algo(code, debug_lines=debug_lines, _prototypes=checks.signatures)
    if not all_errors:
        all_errors = checks.finish(symbol_table, record_types, constants, check_type_compatibility)
    return result, all_errors
