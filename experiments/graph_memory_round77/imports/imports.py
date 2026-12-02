"""Static sibling imports. The policy sees only one Python file and its direct directory."""
import ast
from collections import Counter, defaultdict
from pathlib import PurePosixPath
import warnings
from shared import anon, safe


def grams(stem):
    txt = "^^" + stem + "$$"
    return {txt[i:i+3] for i in range(len(txt)-2)}


def imported(path, source, neighbours):
    directory = PurePosixPath(path).parent
    pkg = () if directory.as_posix() == "." else directory.parts
    stems = {PurePosixPath(p).stem: p for p in neighbours}
    try:
        # Parsing never executes source modules or their imports.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source, filename="<anchor>")
    except (SyntaxError, ValueError, UnicodeError, RecursionError):
        return None
    load = Counter(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))
    first, names = {}, defaultdict(set)
    imports = sorted((n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))),
                     key=lambda n: (n.lineno, n.col_offset))
    def add(parts, binding, index):
        if len(parts) != len(pkg)+1 or tuple(parts[:-1]) != tuple(pkg) or parts[-1] not in stems:
            return False
        p = stems[parts[-1]]
        first.setdefault(p, index)
        names[p].add(binding)
        return True
    index = 0
    for node in imports:
        if isinstance(node, ast.ImportFrom):
            if node.level > len(pkg):
                continue
            prefix = pkg[:len(pkg)-node.level+1] if node.level else ()
            module = prefix + tuple(node.module.split(".") if node.module else ())
        for name in node.names:
            index += 1
            if isinstance(node, ast.Import):
                add(name.name.split("."), name.asname or name.name.split(".")[0], index)
            else:
                binding = name.asname or name.name
                if tuple(module) == tuple(pkg):
                    add((*module, name.name), binding, index)
                else:
                    add(module, binding, index)
    return {p: [sum(load[n] for n in names[p]), first[p]] for p in first}


def project(path, raw, children):
    names = sorted(p for p in children if p != path and safe(p))
    features = imported(path, raw, names)
    lexical = grams(PurePosixPath(path).stem)
    rows = []
    for p in names:
        source = (features or {}).get(p)
        overlap = len(lexical & grams(PurePosixPath(p).stem))
        rows.append([anon(p), overlap, *(source if source is not None else (None, None))])
    return rows, features is not None
