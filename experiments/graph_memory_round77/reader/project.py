"""Create path-and-identifier cards from frozen unlabeled observations and pinned anchor sources."""
import ast
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import gzip
import json
from pathlib import Path, PurePosixPath
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent/"deploc"))
from collect import get, raw_url
from replay import digest, load

SCOPE_NODES = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
OPAQUE = (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def as_module(path):
    if not path or not path.endswith(".py"):
        return None
    return path[:-3].replace("/", ".").removesuffix(".__init__")


def parent_module(node, path):
    parts = []
    if node.level:
        pkg = list(PurePosixPath(path).parent.parts)
        if node.level > len(pkg):
            return None
        parts = pkg[:len(pkg)-node.level+1]
    if node.module:
        parts += node.module.split(".")
    return ".".join(parts)


def attr_chain(node):
    if isinstance(node, ast.Name):
        return (node.id,)
    if isinstance(node, ast.Attribute):
        base = attr_chain(node.value)
        return (*base, node.attr) if base else ()
    return ()


def card(tree, source_path, destination):
    """Report lexical binding witnesses. Dynamic calls and data flow are outside this projection."""
    wanted = as_module(destination)
    if not wanted:
        return ""
    # Only ordinary named scopes are represented. Skip decorators/default values,
    # comprehensions and lambdas, whose evaluation scope differs from their body.
    parents = {0:None}
    kinds = {0:"module"}
    labels = {0:""}
    writes = defaultdict(Counter)
    imports = []
    reads = []
    line = lambda n: (n.lineno,n.col_offset)

    def visit(node, scope):
        if isinstance(node, OPAQUE):
            return
        if isinstance(node, SCOPE_NODES):
            writes[scope][node.name] += 1
            child = len(parents)
            parents[child] = scope
            kinds[child] = "class" if isinstance(node, ast.ClassDef) else "func"
            labels[child] = ".".join(filter(None,(labels[scope],node.name)))
            if kinds[child] == "func":
                args = node.args
                for a in (*args.posonlyargs,*args.args,*args.kwonlyargs,args.vararg,args.kwarg):
                    if a is not None:
                        writes[child][a.arg] += 1
            for statement in node.body:
                visit(statement, child)
            return
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            base = parent_module(node,source_path) if isinstance(node,ast.ImportFrom) else ""
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or (alias.name.split(".")[0] if isinstance(node,ast.Import) else alias.name)
                writes[scope][bound] += 1
                if isinstance(node,ast.Import):
                    matches = alias.name.removesuffix(".__init__")==wanted
                    chain = (bound,) if alias.asname else tuple(alias.name.split("."))
                else:
                    matches = base is not None and (base.removesuffix(".__init__")==wanted or
                              (base+"."+alias.name).removesuffix(".__init__")==wanted)
                    chain = (bound,)
                if matches:
                    display = alias.name + (" as "+alias.asname if alias.asname else "")
                    imports.append((line(alias),scope,bound,chain,display))
            return
        if isinstance(node,ast.Name) and isinstance(node.ctx,(ast.Store,ast.Del)):
            writes[scope][node.id] += 1
        if isinstance(node,(ast.Global,ast.Nonlocal)):
            # Exclude locally redirected bindings conservatively.
            for name in node.names:
                writes[scope][name] += 1
        if isinstance(node,ast.ExceptHandler) and node.name:
            writes[scope][node.name] += 1
        if isinstance(node,(ast.MatchAs,ast.MatchStar)) and node.name:
            writes[scope][node.name] += 1
        if isinstance(node, (ast.Name,ast.Attribute)) and isinstance(node.ctx,ast.Load):
            chain = attr_chain(node)
            if chain:
                reads.append((line(node),scope,chain))
        for sub in ast.iter_child_nodes(node):
            visit(sub,scope)

    visit(tree,0)
    imports.sort()
    descriptions = list(dict.fromkeys(i[4] for i in imports))[:8]
    if not descriptions:
        return ""
    used_scopes = []
    for pos,scope,chain in sorted(reads):
        if not scope:
            continue
        owner = scope
        while owner is not None and not writes[owner][chain[0]]:
            owner = parents[owner]
            # Nested classes/functions do not close over an enclosing class namespace.
            while owner is not None and kinds[owner] == "class":
                owner = parents[owner]
        if owner is None or writes[owner][chain[0]] != 1:
            continue
        for ipos, bound_scope, _, access, display in imports:
            if display in descriptions and bound_scope==owner and chain[:len(access)]==access:
                if bound_scope==scope and pos <= ipos:
                    continue
                if labels[scope] not in used_scopes:
                    used_scopes.append(labels[scope])
                break
        if len(used_scopes)==3:
            break
    return "imports=" + ", ".join(descriptions) + " | uses=" + (", ".join(used_scopes) or "(none observed)")


@lru_cache(maxsize=None)
def pinned_tree(repo,base,src,expect):
    if not (src and expect):
        return None
    res = get("GET",raw_url(repo,base,src))
    if res.status_code==404:
        return None
    assert digest(res.content)==expect, (repo,base,src)
    try:
        return ast.parse(res.content)
    except (ValueError,SyntaxError):
        return None


def project(row):
    ranking = row["ranking"]
    base = ranking[:3]
    anchors = {"a":ranking[0] if ranking else None, "c":ranking[2] if len(ranking)>=3 else None}
    sha = (row["source_sha"]+[None,None])[:2]
    targets = {"a":next(iter(row["imports_a"]),None),"c":next(iter(row["imports_c"]),None)}
    cards = {}
    for i, key in enumerate(("a","c")):
        tree = pinned_tree(row["repo"],row["base"],anchors[key],sha[i]) if targets[key] else None
        cards[key] = card(tree,anchors[key],targets[key]) if tree is not None else ""
    return {"id":row["id"], "run":row["run"], "repo":row["repo"], "rev":row["base"],
            "terms":sorted(set(row["terms"]))[:80], "base":base,
            "original4":ranking[3] if len(ranking)>=4 else None,"from_a":targets["a"],"from_c":targets["c"],
            "cards":cards,"anchors":anchors,"anchor_sha":dict(zip(("a","c"),sha))}


def main():
    source = load("inputs.jsonl.gz")  # resolves to the sibling deploc/ path in replay.load
    assert len(source)==87 and len({(r["id"],r["run"]) for r in source})==87
    with ThreadPoolExecutor(max_workers=8) as pool:
        result=list(pool.map(project,source))
    for r in result:
        menu=[p for p in (r["original4"],r["from_a"],r["from_c"]) if p]
        assert len(set(menu))==len(menu) and not (set(menu)&set(r["base"]))
    raw=(json.dumps(result,ensure_ascii=True,separators=(",",":"))+"\n").encode()
    (ROOT/"inputs.json.gz").write_bytes(gzip.compress(raw,mtime=0))
    print("rows",len(result),"sha256",digest(raw),"nonempty cards",
          {k:sum(bool(r["cards"][k]) for r in result) for k in ("a","c")})


if __name__=="__main__":
    main()
