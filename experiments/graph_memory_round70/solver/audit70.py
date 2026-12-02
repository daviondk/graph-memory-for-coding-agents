"""Independent pair enumeration, token admission and optional post-seal verbatim author-suite replay."""
import argparse
import ast
import json
from collections import Counter
from itertools import combinations
from textwrap import indent
from urllib.request import urlopen
from design70 import HERE, OLD, MODES, digest, js, old, safe69, save


def inputs():
    cases=js("panel.json.gz")
    roster=js("roster.json")
    assert set(roster["excluded_prior_ids"])==set(js("roster.json",OLD)["eligible"])
    assert [c["id"] for c in cases]==roster["selected"] and len(set(roster["selected"]))==len(cases)
    assert set(roster["selected"]).isdisjoint(roster["excluded_prior_ids"])
    counts=Counter()
    for c in cases:
        hypotheses=c["hypotheses"]
        valid=[x for x in hypotheses if x["status"]=="ok"]
        kept=[x for x in valid if x["first_matches"]]
        counts["cases"]+=1
        counts["public_visible_calls_available"]+=len(c["observations"])
        counts["attempted_hypotheses_including_original"]+=len(hypotheses)
        counts["admitted_hypotheses"]+=len(valid)
        counts["scheduled_single_hypothesis_probes"]+=len(hypotheses)*len(c["observations"])
        counts["completed_single_hypothesis_probes"]+=len(valid)*len(c["observations"])
        counts["fallback"]+=(len(kept)<2)
        counts["all_public_match"]+=all(o["match"] for o in c["observations"])
        counts["all_public_fail"]+=all(not o["match"] for o in c["observations"])
        seen=set()
        for arm,pool in (("conditional",kept if len(kept)>=2 else valid),("static",valid)):
            scores=[sum(x["outputs"][j]!=y["outputs"][j] for x,y in combinations(pool,2)) for j in range(1,len(c["observations"]))]
            assert scores==c["stats"]["full_scores" if arm=="static" else "conditional_scores"]
            assert c["selected"][arm]==[0,1+scores.index(max(scores))]
            seen.add(tuple(c["selected"][arm]))
        assert c["selected"]["next"]==[0,1]
        seen.add((0,1))
        counts["unique_exposures"]+=len(seen)
        for a,b in combinations(MODES,2):
            counts[f"distinct_{a}_{b}"]+=c["selected"][a]!=c["selected"][b]
    # The selector has access only to predictions and one observed bit per hypothesis.
    tree=ast.parse((HERE/"design70.py").read_text("utf8"))
    src=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="choose")
    assert [x.arg for x in src.args.args]==["predictions","first_matches"]
    return dict(counts)


def reexecute():
    assert all(digest((HERE/n).read_bytes())==h for n,h in js("decision-seal.json").items())
    roster=js("roster.json")
    raw=urlopen(old.URL,timeout=30).read()
    assert digest(raw)==roster["raw_sha256"]
    tests={r["task_id"]:r["test"] for r in map(json.loads,raw.splitlines()) if r["task_id"] in set(roster["selected"])}
    answers=js("decisions.json")
    scores={r["id"]:r["by_mode"] for r in js("case-results.json.gz")}
    total=Counter()
    for c in js("panel.json.gz"):
        q=c["id"]
        checked={}
        candidates={"original":c["source"]}
        for m in MODES:
            a=answers[q]["assignment"][m]["call"]
            raw_edit=answers[q]["calls"][a]["text"].strip()
            no,_,line=raw_edit.partition("|")
            arr=c["source"].splitlines()
            src=None
            if no.isdigit() and 0<int(no)<=len(arr):
                i=int(no)-1
                arr[i]=arr[i][:len(arr[i])-len(arr[i].lstrip())]+line.strip()
                proposed="\n".join(arr)+"\n"
                if digest(proposed)==scores[q][m]["sha"]: src=proposed
            assert src is not None or not scores[q][m]["sha"]
            candidates[m]=src
        for arm,src in candidates.items():
            total["logical_checks"]+=1
            if src not in checked:
                if src is None: checked[src]=False
                else:
                    # Preserve the authors' final check(fn) exactly as released.
                    module="def verbatim_suite():\n"+indent(src+"\n"+tests[q]+"\nreturn True\n","    ")
                    obs=safe69.sandbox(dict(source=module,entry="verbatim_suite",cases=[dict(args="()",expect="True",truth=False)]))
                    ok=bool(obs.get("observations",[{}])[0].get("match",False))
                    checked[src]=ok
                    total["unique_program_executions"]+=1
                    total[obs["status"]]+=1
            assert checked[src]==scores[q][arm]["full"],(q,arm)
            total["pass_"+arm]+=checked[src]
    return dict(total)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--score",action="store_true")
    cli.add_argument("--verify",action="store_true")
    opt=cli.parse_args()
    name="audit-results.json" if opt.score else "design-audit.json"
    d=reexecute() if opt.score else inputs()
    if opt.verify: assert d==js(name)
    else: save(name,d)
    print(json.dumps(d,sort_keys=True))
