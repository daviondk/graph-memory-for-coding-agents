"""Run the unmodified minPath assertions with an inert name for its discarded bare 'print' expression."""
import argparse
import ast
import json
from textwrap import indent
from urllib.request import urlopen
from common import MODES,OLD,design,digest,read,safe69,write
from grade69 import patch,pair


def complete():
    cases=read("case-results.json.gz")
    # Apply only to the independently identified harmless stray expression in the official test.
    absent=[r for r in cases if r["unscorable"]]
    assert len(absent)==1 and absent[0]["id"]=="Python/129"
    row=absent[0]
    q=row["id"]
    raw=urlopen(design.URL,timeout=20).read()
    assert digest(raw)==read("roster.json")["raw_sha256"]
    suite=next(s["test"] for s in map(json.loads,raw.splitlines()) if s["task_id"]==q)
    assert digest(suite)==row["suite_sha"]=="73efc74a15db031d59671275db0edc4aaa3eac470c181c5d90de962f01be0d46"
    tree=ast.parse(suite)
    all_names=[n for n in ast.walk(tree) if isinstance(n,ast.Name) and n.id=="print"]
    bare=[n.value for n in ast.walk(tree) if isinstance(n,ast.Expr) and isinstance(n.value,ast.Name) and n.value.id=="print"]
    assert len(all_names)==len(bare)==1 and bare[0] is all_names[0] and isinstance(bare[0].ctx,ast.Load)
    original=next(r for r in read("panel.json.gz") if r["id"]==q)
    d=read("decisions.json")[q]
    programs={"original":original["source"]}
    for m in MODES:
        programs[m]=patch(original,d["calls"][d["assignment"][m]["call"]]["text"])[0]
    scores={}
    for s in set(programs.values()):
        if s is None:
            scores[None]=False
            continue
        tree_candidate=ast.parse(s)
        assert not any(isinstance(n,ast.Name) and n.id=="print" for n in ast.walk(tree_candidate))
        # lookup(print) succeeds and its value is immediately discarded, as in ordinary Python.
        script="def verbatim_suite():\n"+indent(s+"\nprint = None\n"+suite+"\nreturn True\n","    ")
        check=safe69.sandbox(dict(source=script,entry="verbatim_suite",cases=[dict(args="()",expect="True",truth=False)]))
        assert check["status"]=="ok"
        o=check["observations"][0]
        assert o["kind"] in ("value","exception"),(s,o)
        scores[s]=o["match"]
    by_mode={m:scores[v] for m,v in programs.items()}
    for m,v in by_mode.items():
        row["by_mode"][m]["full"]=v
    row["unscorable"]=False
    pairs={k:pair(cases,"contrastive",k) for k in ("recent","first_failure","empty","full")}
    full={k:sum(r["by_mode"][k]["full"] for r in cases) for k in ("original",*MODES)}
    old=read("results.json",OLD)["totals"]
    return dict(case=q,self_invoking_official_suite_sha256=digest(suite),discarded_name_line=all_names[0].lineno,
                new_executable_capabilities=0,mode_success=by_mode,independent_full56=full,paired= pairs,
                descriptive_all72={k:full[k]+old[k]["full"] for k in full})


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    o=complete()
    if args.verify:
        assert o==read("sensitivity.json")
    else:
        write("sensitivity.json",o)
    print(o)
