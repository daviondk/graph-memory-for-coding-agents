"""Open fields only. Build separate public-answer envelopes and model packets."""
import argparse
import ast
import re
from collections import Counter
from urllib.request import urlopen

from common71 import HERE, OLD, PRIOR, digest, fingerprints, old, read, safe69, save

FILES = ["common71.py","prepare71.py","run71.py","select71.py","score71.py","PROTOCOL_RU.md",
         "panel.json.gz","expectations.json.gz","roster.json",
         "../../graph_memory_round69/solver/design69.py","../../graph_memory_round69/solver/safe69.py",
         "../../graph_memory_round69/solver/grade69.py","../../graph_memory_round69/solver/run69.py",
         "../../graph_memory_round67/solver/run.py","../../graph_memory_round65/reader/reader.py",
         "../../graph_memory_round64/solver/solve.py"]


def build():
    previous = set(read("roster.json", OLD)["eligible"]) | set(read("roster.json", PRIOR)["selected"])
    assert len(previous) == 97
    buf = urlopen(old.URL, timeout=30).read()
    assert digest(buf) == read("roster.json", OLD)["raw_sha256"]
    public = ({k:r[k] for k in old.FIELDS} for r in map(__import__('json').loads,buf.splitlines()) if r['task_id'] not in previous)
    panel, envelopes, ledger = [], {}, {}
    for row in sorted(public, key=lambda x:digest("R71/order/"+x["task_id"])):
        q = row["task_id"]
        body = row["buggy_solution"]
        source = (row["declaration"].rstrip()+"\n"+body.rstrip()+"\n").lstrip("\n")
        if len(body)>1800 or sum(bool(x.strip()) for x in body.splitlines())>64 or not safe69.validate(source):
            ledger[q] = "source_filter"
            continue
        examples = {}
        for e in safe69.literals(row["example_test"])[0]:
            examples.setdefault(e["args"],e)
        cases=list(examples.values())[:6]
        if len(cases)<2:
            ledger[q] = "fewer_than_two"
            continue
        doc = ast.get_docstring(ast.parse(row["prompt"]).body[-1]) or ""
        desc = re.split(r"(?im)^[ \t]*(?:>>>|(?:for )?examples?\s*[:.]?)",doc,maxsplit=1)[0].strip()
        panel.append(dict(id=q,entry=row["entry_point"],source=source,description=desc,
                          probes=[dict(args=e["args"],truth=e["truth"]) for e in cases]))
        envelopes[q] = [e["expect"] for e in cases]
        ledger[q] = "selected"
    ids = [r["id"] for r in panel]
    assert len(ids)==len(set(ids))==29 and set(ids).isdisjoint(previous)
    return dict(selected=ids,counts=dict(Counter(ledger.values())),ledger=ledger,excluded=sorted(previous),
                raw_sha256=digest(buf),url=old.URL), panel, envelopes


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    roster,panel,env=build()
    for f,obj in (("roster.json",roster),("panel.json.gz",panel),("expectations.json.gz",env)):
        if args.verify: assert read(f)==obj
        else: save(f,obj)
    seal=fingerprints(FILES)
    if args.verify: assert read("input-seal.json")==seal
    else: save("input-seal.json",seal)
    print(roster["counts"])
