"""Build the public-only adaptive diagnostic panel. The selector never receives candidate future labels."""
import argparse
import ast
import gzip
import io
import json
import re
import sys
import tokenize
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "graph_memory_round69/solver"
sys.path.insert(0, str(OLD))
import design69 as old
import safe69

MODES = ("conditional","static","next")
GROUPS = (("+","-","*","//","%","/"),("==","!=","<","<=",">",">="),("and","or"),("0","1","2"),("True","False"))
REPLACE = {x:[y for y in group if x != y] for group in GROUPS for x in group}
digest = old.digest


def js(name, folder=HERE):
    buf=(folder/name).read_bytes()
    return json.loads(gzip.decompress(buf) if name.endswith(".gz") else buf)


def save(name, value):
    buf=(json.dumps(value,ensure_ascii=False,sort_keys=True,indent=None if name.endswith(".gz") else 2)+"\n").encode()
    (HERE/name).write_bytes(gzip.compress(buf,mtime=0) if name.endswith(".gz") else buf)


def hypotheses(q, source):
    lines=source.splitlines(keepends=True)
    offsets=[0]
    for line in lines: offsets.append(offsets[-1]+len(line))
    candidates=set()
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.string not in REPLACE: continue
        row,col=tok.start
        start=offsets[row-1]+col
        for other in REPLACE[tok.string]:
            trial=source[:start]+other+source[start+len(tok.string):]
            if safe69.validate(trial): candidates.add(trial)
    return [source]+sorted(candidates,key=lambda s:digest("R70/mutation/"+q+"/"+s))[:24]


def choose(predictions, first_matches):
    # A row contains outputs only; the fixed first label has already been tested.
    all_rows=list(range(len(predictions)))
    consistent=[i for i in all_rows if first_matches[i]]
    def scores(pool):
        values=[]
        for j in range(1,len(predictions[0])):
            bins=Counter(predictions[i][j] for i in pool)
            values.append((len(pool)**2-sum(n*n for n in bins.values()))//2)
        return values
    fixed=scores(all_rows)
    adaptive=scores(consistent if len(consistent)>=2 else all_rows)
    best=lambda v: 1+v.index(max(v))
    return {"conditional":[0,best(adaptive)],"static":[0,best(fixed)],"next":[0,1]},dict(
        full_scores=fixed,conditional_scores=adaptive,consistent=len(consistent),pool=len(all_rows),fallback=len(consistent)<2)


def make(row):
    q=row["task_id"]
    source=(row["declaration"].rstrip()+"\n"+row["buggy_solution"].rstrip()+"\n").lstrip("\n")
    if len(row["buggy_solution"])>1800 or sum(bool(x.strip()) for x in row["buggy_solution"].splitlines())>64 or not safe69.validate(source):
        return "source_filter",None
    examples={}
    for e in safe69.literals(row["example_test"])[0]: examples.setdefault(e["args"],e)
    cases=list(examples.values())[:6]
    if len(cases)<3: return "fewer_than_three",None
    job=dict(source=source,entry=row["entry_point"],cases=cases)
    result=safe69.sandbox(job)
    if result["status"]!="ok" or any(v["kind"]=="budget" for v in result["observations"]):
        return "base_unavailable",None
    observations=result["observations"]
    candidates=hypotheses(q,source)
    prediction,first,details=[],[],[]
    # Probe workers are only given the first expected label and a dummy constant for all future labels.
    sanitized=[cases[0]]+[dict(args=e["args"],expect="None",truth=False) for e in cases[1:]]
    def replay(src):
        out=safe69.sandbox(dict(source=src,entry=row["entry_point"],cases=sanitized))
        o=out.get("observations",[])
        status=out["status"] if out["status"]!="ok" else ("budget" if any(v["kind"]=="budget" for v in o) else "ok")
        return src,status,o
    with ThreadPoolExecutor(max_workers=2) as threads:
        for src,status,probes in threads.map(replay,candidates):
            detail=dict(sha=digest(src),status=status)
            if status=="ok":
                outputs=[(v["kind"],v["value"]) for v in probes]
                if src==source:
                    assert outputs==[(v["kind"],v["value"]) for v in observations]
                prediction.append(outputs)
                first.append(probes[0]["match"])
                detail.update(first_matches=first[-1],outputs=[digest(json.dumps(k,ensure_ascii=False)) for k in outputs])
            details.append(detail)
    assert prediction
    selected,info=choose(prediction,first)
    doc=ast.get_docstring(ast.parse(row["prompt"]).body[-1]) or ""
    desc=re.split(r"(?im)^[ \t]*(?:>>>|(?:for )?examples?\s*[:.]?)",doc,maxsplit=1)[0].strip()
    return "selected",dict(id=q,entry=row["entry_point"],source=source,description=desc,
                           observations=observations,selected=selected,stats=info,hypotheses=details)


def prepare():
    old_roster=js("roster.json",OLD)
    exclude=set(old_roster["eligible"])
    raw=urlopen(old.URL,timeout=25).read()
    assert digest(raw)==old_roster["raw_sha256"] and len(exclude)==72
    rows=[{k:v[k] for k in old.FIELDS} for v in map(json.loads,raw.splitlines()) if v["task_id"] not in exclude]
    ledger={}
    panel=[]
    for row in sorted(rows,key=lambda r:digest("R70/order/"+r["task_id"])):
        status,case=make(row)
        ledger[row["task_id"]]=status
        if case:
            panel.append(case)
            print(len(panel),case["id"],case["entry"],case["selected"],flush=True)
    ids=[c["id"] for c in panel]
    assert set(ids).isdisjoint(exclude)
    return panel,dict(selected=ids,source_url=old.URL,raw_sha256=digest(raw),parent_roster_sha256=digest((OLD/"roster.json").read_bytes()),
                      excluded_prior_ids=sorted(exclude),counts=dict(Counter(ledger.values())),unselected_or_selected=ledger)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    p,r=prepare()
    if args.verify: assert p==js("panel.json.gz") and r==js("roster.json")
    else:
        save("panel.json.gz",p)
        save("roster.json",r)
    print(r["counts"],flush=True)
