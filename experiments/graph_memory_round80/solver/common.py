"""Source inventory for three pinned snapshots. No benchmark solutions or judge labels."""
import ast
from collections import defaultdict
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R79 = EXP / "graph_memory_round79/benchmark"
sys.path.insert(0, str(R79))
import cards

h = cards.h
TASKS = cards.TASKS
IMAGES = {
    "pallets__click-1915": "0f0434c582fd1c89647777b4250bb3c579e2d42577a3ca4d251f556445f9b666",
    "ipython__traitlets-670": "8b370634e78960e014e6b011059afd6e40511b158e66ee2994230c4e457e233a",
    "alteryx__woodwork-640": "c272baa5aa5925f73af651a9feb3505314a03a5b22f4f625a74d853be9f2868b",
}

def save(name, value):
    payload = (json.dumps(value, ensure_ascii=True, sort_keys=True,
                          indent=None if name.endswith(".gz") else 2) + "\n").encode()
    (HERE / name).write_bytes(gzip.compress(payload, mtime=0) if name.endswith(".gz") else payload)

def load(name):
    data = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)

def inventory(iid):
    sources, hashes, definitions = {}, {}, {}
    for path, fullpath in sorted(cards.old.source_files(TASKS[iid]).items()):
        raw = fullpath.read_bytes()
        hashes[path] = h(raw)
        lines = raw.decode("utf8").splitlines()
        sources[path] = lines
        by_name = defaultdict(list)
        def visit(nodes, prefix):
            for node in nodes:
                if isinstance(node, ast.ClassDef):
                    visit(node.body, prefix + node.name + ".")
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    by_name[prefix + node.name].append(node)
        visit(ast.parse(raw).body, "")
        for name, nodes in by_name.items():
            if len(nodes) > 1:
                continue
            n = nodes[0]
            start = min([n.lineno] + [d.lineno for d in n.decorator_list])
            doc = n.body[0]
            skip = (list(range(doc.lineno, doc.end_lineno + 1)) if isinstance(doc, ast.Expr)
                    and isinstance(doc.value, ast.Constant) and isinstance(doc.value.value, str) else [])
            key = path + "::" + name
            definitions[key] = dict(path=path, name=name, start=start, end=n.end_lineno, doc=skip)
    return sources, hashes, definitions

def menu(defs, sources, issue, counts):
    text = {key: (d["name"] + " ") * 4 + key + "\n" + "\n".join(sources[d["path"]][d["start"]-1:d["end"]])
            for key, d in defs.items()}
    names = {key: key.replace("::", " ").replace(".", " ") for key in defs}
    hit = {key for key, d in defs.items() if f'{d["path"]}:{d["start"]}' in counts}
    ranked = cards.old.rank(text, issue)
    lists = [ranked, [key for key in ranked if key in hit], cards.old.rank(names, issue)]
    result = []
    for index in range(max(map(len, lists))):
        for seq in lists:
            if index < len(seq) and seq[index] not in result:
                result.append(seq[index])
    return result, hit
