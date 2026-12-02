"""Post-seal diagnostic: confirm each released canonical program passes and count literal overlap."""
import argparse
import ast
import json
import re
from urllib.request import urlopen
from design70 import HERE, OLD, digest, js, old, safe69, save


def calibrate():
    assert all(digest((HERE/n).read_bytes())==v for n,v in js("decision-seal.json").items())
    roster=js("roster.json")
    buf=urlopen(old.URL,timeout=30).read()
    assert digest(buf)==roster["raw_sha256"]
    selected=set(roster["selected"])
    raw={r["task_id"]:r for r in map(json.loads,buf.splitlines()) if r["task_id"] in selected}
    report={}
    for c in js("panel.json.gz"):
        q=c["id"]
        row=raw[q]
        src=(row["declaration"].rstrip()+"\n"+row["canonical_solution"].rstrip()+"\n").lstrip("\n")
        official=safe69.sandbox(dict(source=src,entry=c["entry"],suite=row["test"]))
        published=[e["args"] for e in safe69.literals(row["test"])[0]]
        public={e["args"] for e in c["observations"]}
        inline=set()
        for start in re.finditer(r"\b"+re.escape(c["entry"])+r"\s*\(",c["description"]):
            for j in range(start.end(),len(c["description"])):
                if c["description"][j] != ")": continue
                try:
                    node=ast.parse(c["description"][start.start():j+1],mode="eval").body
                    args=repr(tuple(ast.literal_eval(a) for a in node.args))
                except (ValueError,SyntaxError,AttributeError): continue
                inline.add(args)
                break
        report[q]=dict(canonical_sha=digest(src),passed=official.get("passed",False),status=official["status"],
                       official_literal_assertions=len(published),public_literal_overlap=sum(v in public for v in published),
                       novel_but_already_in_description=sum(v not in public and v in inline for v in published))
    return dict(items=report,n=len(report),canonical_passed=sum(v["passed"] for v in report.values()),
                unseen_literal_assertions_against_prose=sum(v["novel_but_already_in_description"] for v in report.values()))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    out=calibrate()
    if args.verify: assert out==js("calibration.json")
    else: save("calibration.json",out)
    print(out["canonical_passed"],out["n"],out["unseen_literal_assertions_against_prose"])
