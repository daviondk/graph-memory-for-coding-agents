"""Validate all five edited policies using the pinned authors' scoring functions on token-equivalent file bodies."""
import argparse
import ast
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
from urllib.request import urlopen
from evaluate_codenib import BUDGETS, CANONICAL, METHODS
from rank_codenib import BASE, HERE, RANK_FILE, RANK_SHA, checked_source, read, write

PIN="07014c986f3deadb1548c62b32c0ffbe6a81465d"
FILES={"baseline.py":"5a82f9a087eb90f9ada2ad6b6047fe8b9781b013749f3d176b1cbdbe7b7f05d1",
       "bcy_curve.py":"83aa1fd4729d2ce9f452ed41ed442213d7078e0ea3535438408c509f84d482c3"}


def scorer(cache):
    # Load only the named, published pure scoring definitions. Keep tokenization and pack logic intact.
    names={"recall_at","reciprocal_rank","count_tokens","dedupe_paths","pack_files","evaluate_sample"}
    scope={"TOKEN_RE":re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[^A-Za-z0-9_\s]",re.UNICODE),
           "DEFAULT_COVERAGE_THRESHOLDS":(1,16,32,64,128)}
    for f,expected in FILES.items():
        path=cache/f
        if not path.exists():
            url=f"https://raw.githubusercontent.com/eyuansu62/agent-retrieval-bench/{PIN}/src/agent_retrieval_bench/{f}"
            path.write_bytes(urlopen(url,timeout=60).read())
        source=path.read_bytes()
        assert sha256(source).hexdigest()==expected
        tree=ast.parse(source,filename=f)
        nodes=[n for n in tree.body if isinstance(n,ast.ImportFrom) and n.module=="__future__"
               or isinstance(n,ast.FunctionDef) and n.name in names]
        exec(compile(ast.Module(body=nodes,type_ignores=[]),f,"exec"),scope)
    assert names<=scope.keys()
    scope["count_tokens"]=lru_cache(maxsize=6000)(scope["count_tokens"])
    return scope


@lru_cache(maxsize=5000)
def body(n,nonempty):
    return "x "*n if n else (" " if nonempty else "")


class CostPreservingCorpus:
    def __init__(self,row,costs):
        self.repo,self.base=row["repo"],row["base"]
        self.costs=dict(zip(row["paths"],costs,strict=True))

    def file_text(self,repo,base,path):
        assert (repo,base)==(self.repo,self.base)
        c=self.costs[path]
        return body(c[1],c[2]) if c else None


def audit(cache):
    authors=scorer(cache)
    inputs=read(HERE/"inputs.json.gz");orders=read(HERE/"ranks.json.gz");labels=read(HERE/"labels.json.gz")["observations"]
    individual=read(HERE/"per-query.json.gz");canonical=read(CANONICAL)
    published={x["sample_id"]:x["ranked_files"] for x in checked_source(cache,RANK_FILE,RANK_SHA)}
    checked=0
    for q,r in inputs.items():
        g=canonical[q]["gold_files"]
        store=CostPreservingCorpus(r,labels[q]["costs"])
        for method in METHODS:
            top=[r["paths"][i] for i in orders[q][method]]
            full=top+published[q][20:]
            detail=dict(sample_id=q,repo=r["repo"],base_commit=r["base"],top_files=top)
            calculated={f"Recall@{k}":authors["recall_at"](set(g),full,k) for k in (1,5,10,20)}
            calculated["Hit@5"]=int(bool(set(top[:5])&set(g)))
            calculated["MRR"]=authors["reciprocal_rank"](set(g),full)
            packed=authors["evaluate_sample"](detail,g,store,BUDGETS)["packed"]
            calculated.update({f"BCY@{b}":packed[b]["bcy"] for b in BUDGETS})
            assert calculated==individual[q][method],(q,method,calculated,individual[q][method])
            checked+=len(calculated)
    return dict(cells=checked,methods=len(METHODS),queries=len(inputs),evaluator=PIN,module_sha256=FILES,
                corpus="Canonical headers, actual token counts and the original nonempty flag. Token-equivalent bodies are used only for scorer verification.")


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--cache",type=Path,default=BASE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res=audit(args.cache)
    if args.verify:
        assert res==read(HERE/"scorer-audit.json")
    else:
        write(HERE/"scorer-audit.json",res)
    print(res)
