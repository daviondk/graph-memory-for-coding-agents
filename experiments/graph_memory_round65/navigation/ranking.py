"""Parse import declarations in the visible numbered receipt and rank only available paths."""
import ast
import re
from pathlib import PurePosixPath

NUMBER = re.compile(r"^[ \t]*(\d+)(?:\t|[ \t]*→)(.*)$")
START = re.compile(r"^(?:from[ \t.]+|import[ \t]+)")
TOKEN = re.compile(r"[a-z0-9]+")
RULES = ("recency", "path", "recency_path", "imports", "placebo")


def declarations(body):
    numbered = {}
    for raw in body.splitlines():
        m = NUMBER.match(raw)
        if m:
            numbered[int(m[1])] = m[2]
    consumed = set()
    for no, line in sorted(numbered.items()):
        if no in consumed or not START.match(line.lstrip()):
            continue
        chunk = []
        for n in range(no,no+16):
            if n not in numbered:
                break
            chunk.append(numbered[n].lstrip() if n==no else numbered[n])
            try:
                st = ast.parse("\n".join(chunk)).body
            except (SyntaxError,ValueError):
                continue
            if len(st)==1 and isinstance(st[0],(ast.Import,ast.ImportFrom)):
                yield st[0]
                consumed.update(range(no,n+1))
            break


def imports(anchor, body, paths):
    if not anchor.endswith(".py"):
        return []
    out = []
    parent = list(PurePosixPath(anchor).parts[:-1])
    for st in declarations(body):
        if isinstance(st,ast.Import):
            modules = [a.name.split(".") for a in st.names]
            roots = ([],["src"],["lib"])
        else:
            group = st.module.split(".") if st.module else []
            modules = ([group] if group else []) + [group + a.name.split(".") for a in st.names if a.name!="*"]
            if st.level:
                if st.level-1 > len(parent):
                    continue
                roots = (parent[:len(parent)-(st.level-1)],)
            else:
                roots = ([],["src"],["lib"])
        for mod in modules:
            for root in roots:
                stem = "/".join(root+mod)
                for path in (stem+".py", stem+"/__init__.py"):
                    if path != anchor and path in paths and path not in out:
                        out.append(path)
                        if len(out)==8:
                            return out
    return out


def features(path):
    f = PurePosixPath(path)
    return (f.parts[:-1], frozenset(TOKEN.findall(f.stem.lower())), f.suffix)


def similarity(a,b):
    common = 0
    for p,q in zip(a[0], b[0]):
        if p!=q:
            break
        common += 1
    union = a[1] | b[1]
    jaccard = len(a[1] & b[1])/len(union) if union else 0
    return -common,-jaccard,-int(a[2]==b[2])


def insert(base, selected):
    if not selected:
        return list(base)
    return list(base[:1])+list(selected)+[x for x in base[1:] if x not in selected]


def orders(row):
    seen = row["seen"]
    prior = set(seen)
    lex = list(row["lex"])
    path = list(row["path"])
    base = seen+[c for c in path if c not in prior]
    choices = set(row["edges"])-prior-set(base[:1])
    real = [c for c in base if c in choices][:2]
    return (seen + [c for c in lex if c not in prior], path, base, insert(base,real), insert(base,row["placebo"]))


def prepare(anchor, body, history, catalog, ids, feature_table):
    options = set(catalog).union(history) - {anchor}
    if not options:
        return dict(lex=[],path=[],seen=[],edges=[],placebo=[])
    lex = sorted(options)
    source = feature_table[anchor]
    by_path = sorted(lex, key=lambda x:similarity(source,feature_table[x]))
    seen = [p for p in reversed(history) if p!=anchor]
    seen = list(dict.fromkeys(seen))
    seen_set = set(seen)
    base = seen+[p for p in by_path if p not in seen_set]
    edges = imports(anchor,body,catalog)
    eligible = set(edges) - seen_set - set(base[:1])
    real = [p for p in base if p in eligible][:2]
    rank = {p:i for i,p in enumerate(base)}
    available = [p for p in base[1:] if p not in seen_set and p not in edges and p.endswith(".py")]
    fake = []
    for p in real:
        if not available:
            break
        q = min(available, key=lambda q:(abs(rank[p]-rank[q]),rank[q]))
        fake.append(q)
        available.remove(q)
    return {k:[ids[p] for p in lst] for k,lst in (("lex",lex),("path",by_path),("seen",seen),("edges",edges),("placebo",fake))}
