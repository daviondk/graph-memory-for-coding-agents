"""Build the function memory using only the archived R74 recommendations and clean modules."""
import ast
import gzip
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
spec = importlib.util.spec_from_file_location("r75inputs", EXP / "graph_memory_round75/solver/inputs.py")
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
h = old.h
data = old.DATA
wood = data / "x20-r49-woodwork-actors"
TASKS = {**old.TASKS, "alteryx__woodwork-640": dict(src=wood / "repository", pkg="woodwork",
         issue=wood / "problem.txt", base="7bde24e9c9b5c5a0e228b4c62c094fced9901c3b")}
ARMS = ("LEX", "EDGE", "ONE")

def write(name, data):
    (HERE / name).write_bytes((json.dumps(data, ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode())

def read(name):
    return json.loads((HERE / name).read_bytes())

def build():
    archive = EXP / "graph_memory_round74/official/predictions.json.gz"
    historic = {r["id"]: r["arms"]["mix_fifo"] for r in json.loads(gzip.decompress(archive.read_bytes()))["rows"]}
    output = {"history_sha256": h(archive.read_bytes()), "tasks": {}}
    for iid, task in TASKS.items():
        issue = task["issue"].read_text("utf8")
        paths = old.source_files(task)
        names = {h(p)[:16]: p for p in paths}
        picked = [names[k] for k in historic[iid] if k in names][:3]
        assert picked and len(picked) == len(set(picked))
        index, corpus, links, module_sha = {}, {}, set(), {}
        for path in picked:
            raw = paths[path].read_bytes()
            module_sha[path] = h(raw)
            text = raw.decode("utf8")
            lines = text.splitlines()
            defs = {}
            def visit(body, scope=()):
                for n in body:
                    if isinstance(n, ast.ClassDef):
                        visit(n.body, scope + (n.name,))
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        name = ".".join(scope + (n.name,))
                        defs.setdefault(name, []).append((scope, n))
            visit(ast.parse(text).body)
            unique = {name: records[0] for name, records in defs.items() if len(records) == 1}
            for name, (scope, n) in unique.items():
                key = path + "::" + name
                index[key] = dict(path=path, name=name, start=n.lineno, end=n.end_lineno)
                content = "\n".join(lines[n.lineno-1:n.end_lineno])
                corpus[key] = (name + " ") * 3 + path + " " + content
                # Ignore nested closures/classes, decorators, and calls in defaults.
                queue = list(n.body)
                while queue:
                    child = queue.pop()
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                        continue
                    if isinstance(child, ast.Call):
                        f, dest = child.func, None
                        if isinstance(f, ast.Name):
                            dest = f.id
                        elif scope and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ("self", "cls"):
                            dest = ".".join(scope + (f.attr,))
                        if dest in unique and dest != name:
                            links.add((key, path + "::" + dest))
                    queue.extend(ast.iter_child_nodes(child))
        ranking = old.rank(corpus, issue)
        a, b = ranking[:2]
        linked = {y if x == a else x for x, y in links if a in (x, y)}
        neighbor = next((k for k in ranking if k in linked), b)
        selection = {"ONE": [a], "LEX": [a, b], "EDGE": [a, neighbor]}
        output["tasks"][iid] = dict(issue_sha=h(issue), base=task["base"], modules=module_sha,
            history_recommendations=picked, functions=len(index), edges=len(links), seed_neighbors=sorted(linked),
            neighbor_lexical_rank=ranking.index(neighbor)+1, selection=selection,
            selected_cards={k:index[k] for k in sorted({k for ls in selection.values() for k in ls})})
    return output

if __name__ == "__main__":
    write("selection.json", build())
