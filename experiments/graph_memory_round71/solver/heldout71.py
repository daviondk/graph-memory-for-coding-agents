"""Post-seal secondary check on official literal arguments outside the public probe pool."""
import argparse
import ast
import json
import re
from collections import Counter
from urllib.request import urlopen
from common71 import digest, old, read, safe69, save, verify
from grade69 import patch


def inline(c):
    values=set()
    for hit in re.finditer(r"\b"+re.escape(c["entry"])+r"\s*\(",c["description"]):
        for end in range(hit.end(),len(c["description"])):
            if c["description"][end]!=")": continue
            try:
                expr=ast.parse(c["description"][hit.start():end+1],mode="eval").body
                arg=repr(tuple(ast.literal_eval(v) for v in expr.args))
            except (ValueError,SyntaxError,AttributeError): continue
            values.add(arg)
            break
    return values


def check():
    verify("decision-seal.json")
    r=read("roster.json"); panel=read("panel.json.gz"); calls=read("calls.json.gz"); picks=read("decisions.json.gz")
    raw=urlopen(old.URL,timeout=30).read(); assert digest(raw)==r["raw_sha256"]
    author={v["task_id"]:v["test"] for v in map(json.loads,raw.splitlines()) if v["task_id"] in set(r["selected"])}
    results={}
    for c in panel:
        q=c["id"]; pub={v["args"] for v in c["probes"]}|inline(c)
        direct,n=safe69.literals(author[q]); unique={}
        for check in direct:
            if check["args"] not in pub:
                unique.setdefault(check["args"],check)
        extra=list(unique.values())
        programs={k:patch(c,v["text"])[0] for k,v in calls[q].items()}
        successes={}
        for s in dict.fromkeys(programs.values()):
            observed=safe69.sandbox(dict(source=s,entry=c["entry"],cases=extra)).get("observations",[]) if extra and s else []
            successes[s]=[o["match"] for o in observed] if len(observed)==len(extra) else [False]*len(extra)
        by={m:successes[programs[k]] for m,k in picks[q]["choices"].items()}
        results[q]=dict(n=len(extra),pred=by,arguments=[digest(e["args"]) for e in extra],original_asserts=n)
    counts={m:sum(sum(v["pred"][m]) for v in results.values()) for m in picks[q]["choices"]}
    return dict(n_tasks_with_checks=sum(bool(v["n"]) for v in results.values()),distinct_checked=sum(v["n"] for v in results.values()),
        micro_correct=counts,tasks_all_correct={m:sum(bool(v["n"]) and all(v["pred"][m]) for v in results.values()) for m in counts},items=results)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args(); result=check()
    if args.verify: assert result==read("heldout.json.gz")
    else: save("heldout.json.gz",result)
    print(result["n_tasks_with_checks"],result["distinct_checked"],result["micro_correct"],result["tasks_all_correct"],result["items"]["Python/64"])
