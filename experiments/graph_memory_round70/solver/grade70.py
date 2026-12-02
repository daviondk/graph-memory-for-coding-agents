"""Only after a decision commit: execute the released complete check and score hidden literal inputs."""
import argparse
import ast
import json
import random
from collections import Counter
from math import comb
from urllib.request import urlopen
from design70 import HERE, MODES, digest, js, old, safe69, save
from grade69 import outcome, patch


def paired(rows,a,b):
    dif=[int(x["by_mode"][a]["full"])-int(x["by_mode"][b]["full"]) for x in rows]
    n=len(rows)
    wins,losses=dif.count(1),dif.count(-1)
    d=wins+losses
    p=min(1.,2*sum(comb(d,i) for i in range(min(wins,losses)+1))/2**d)
    rng=random.Random(700317)
    samples=sorted(sum(rng.choices(dif,k=n))/n for _ in range(20000))
    return dict(n=n,wins=wins,losses=losses,both_pass=sum(x["by_mode"][a]["full"] and x["by_mode"][b]["full"] for x in rows),
                both_fail=sum(not x["by_mode"][a]["full"] and not x["by_mode"][b]["full"] for x in rows),
                delta_fraction=sum(dif)/n,percentile95_fraction=[samples[499],samples[19499]],exact_sign_p=p,
                different_edits=sum(x["by_mode"][a]["sha"]!=x["by_mode"][b]["sha"] for x in rows))


def grade():
    assert all(digest((HERE/n).read_bytes())==h for n,h in js("decision-seal.json").items())
    panel,roster,answers=js("panel.json.gz"),js("roster.json"),js("decisions.json")
    raw=urlopen(old.URL,timeout=30).read()
    assert digest(raw)==roster["raw_sha256"]
    suites={r["task_id"]:r["test"] for r in map(json.loads,raw.splitlines()) if r["task_id"] in set(roster["selected"])}
    assert set(suites)==set(answers)==set(roster["selected"])
    rows=[]
    for c in panel:
        q=c["id"]
        public=[{k:v[k] for k in ("args","expect","truth")} for v in c["observations"]]
        pub_args={v["args"] for v in public}
        tc=suites[q]
        full_lit,n_assert=safe69.literals(tc)
        held=[v for v in full_lit if v["args"] not in pub_args]
        candidates={"original":(c["source"],"original")}
        for m in MODES:
            key=answers[q]["assignment"][m]["call"]
            candidates[m]=patch(c,answers[q]["calls"][key]["text"])
        scores={src:outcome(c,tc,src,public,held) for src,_ in set(candidates.values())}
        result={m:dict(**scores[s],status=why,sha=digest(s) if s else None) for m,(s,why) in candidates.items()}
        rows.append(dict(id=q,entry=c["entry"],by_mode=result,public=len(public),official_sha=digest(tc),
                         direct_asserts=len(full_lit),all_assert_nodes=n_assert,novel_asserts=len(held),selected=c["selected"]))
    totals={}
    for m in ("original",*MODES):
        v=[r["by_mode"][m] for r in rows]
        totals[m]=dict(full=sum(x["full"] for x in v),invalid=sum(x["full_status"]=="invalid_edit" for x in v),
                       public=sum(x["public"] for x in v),novel_literal_passed=sum(x["novel_matches"] for x in v),
                       novel_literal_total=sum(x["novel_total"] for x in v),status=dict(Counter(x["full_status"] for x in v)))
    contrasts={}
    for b in ("static","next"):
        d=[r for r in rows if r["selected"]["conditional"]!=r["selected"][b]]
        contrasts[b]=dict(all=paired(rows,"conditional",b),distinct=paired(d,"conditional",b) if d else None)
    all_calls=[v for t in answers.values() for v in t["calls"].values()]
    return rows,dict(totals=totals,contrasts_against=contrasts,unsupported=sum(r["by_mode"]["original"].get("suite_unsupported",False) for r in rows),
        n=len(rows),logical_calls=len(rows)*len(MODES),physical_calls=len(all_calls),new_input_tokens=sum(c["n_input"] for c in all_calls),
        output_tokens=sum(c["n_output"] for c in all_calls),seconds_in_calls=round(sum(c["elapsed_s"] for c in all_calls),3),
        transport_issues=sum(bool(c["transport_errors"]) for c in all_calls))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    rows,result=grade()
    if args.verify: assert rows==js("case-results.json.gz") and result==js("results.json")
    else:
        save("case-results.json.gz",rows)
        save("results.json",result)
    print(json.dumps(result,ensure_ascii=True))
