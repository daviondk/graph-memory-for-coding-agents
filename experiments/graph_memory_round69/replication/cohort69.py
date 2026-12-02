"""Reconstruct every eligible public input except the 16 previously scored tasks."""
import argparse
import ast
import json
import re
from urllib.request import urlopen
from common import OLD, MODES, design, digest, read, safe69, write


def prepare():
    initial=read("roster.json",OLD)
    old=set(initial["selected"])
    all_eligible=set(initial["eligible"])
    selected=all_eligible-old
    assert len(selected)==56 and len(old)==16 and len(all_eligible)==72
    raw=urlopen(design.URL,timeout=30).read()
    assert digest(raw)==initial["raw_sha256"]
    inputs={r["task_id"]:{k:r[k] for k in design.FIELDS} for r in map(json.loads,raw.splitlines()) if r["task_id"] in selected}
    public=[]
    for q in sorted(selected,key=lambda k:digest("R69/HumanEvalFix/"+k)):
        r=inputs[q]
        src=(r["declaration"].rstrip()+"\n"+r["buggy_solution"].rstrip()+"\n").lstrip("\n")
        assert safe69.validate(src)
        seen=set()
        records=[]
        for item in safe69.literals(r["example_test"])[0]:
            if item["args"] not in seen:
                records.append(item)
                seen.add(item["args"])
        obs=safe69.sandbox(dict(source=src,entry=r["entry_point"],cases=records[:6]))["observations"]
        choices=design.selected(obs)
        old_summary=initial["eligible"][q]
        assert len(obs)==old_summary["examples"] and obs[-1]["match"]==old_summary["recent_pass"]
        assert {k:v for k,v in choices.items() if k != "full"}==old_summary["selected"]
        doc=ast.get_docstring(ast.parse(r["prompt"]).body[-1]) or ""
        desc=re.split(r"(?im)^[ \t]*(?:>>>|(?:for )?examples?\s*[:.]?)",doc,maxsplit=1)[0].strip()
        public.append(dict(id=q,entry=r["entry_point"],source=src,description=desc,observations=obs,selected=choices))
    roster=dict(selected=[c["id"] for c in public],raw_sha256=digest(raw),parent_roster_sha256=digest((OLD/"roster.json").read_bytes()),
                parent_ids=initial["selected"],intersection=sorted(old&selected),total_eligible=len(all_eligible),
                recent_pass=sum(e["observations"][-1]["match"] for e in public),recent_fail=sum(not e["observations"][-1]["match"] for e in public),
                contrasts={f"{a}/{b}":sum(e["selected"][a]!=e["selected"][b] for e in public)
                           for i,a in enumerate(MODES) for b in MODES[i+1:]},
                public_observations=sum(len(c["observations"]) for c in public))
    return public,roster


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    p,r=prepare()
    if args.verify:
        assert p==read("panel.json.gz") and r==read("roster.json")
    else:
        write("panel.json.gz",p)
        write("roster.json",r)
    print({k:v for k,v in r.items() if k not in ("selected","parent_ids")})
