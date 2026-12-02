"""Evaluate already-frozen choices on the complete official test function."""
import argparse
import json
import random
from collections import Counter
from math import comb
from urllib.request import urlopen
from common71 import digest, old, read, safe69, save, verify
from grade69 import patch
from select71 import POLICIES


def contrast(rows,left,right):
    n=len(rows)
    if not n: return None
    dif=[int(x["success"][left])-int(x["success"][right]) for x in rows]
    w,l=dif.count(1),dif.count(-1); d=w+l; rng=random.Random(710317)
    samples=sorted(sum(rng.choices(dif,k=n))/n for _ in range(20000))
    return dict(n=n,wins=w,losses=l,ties=n-d,delta=sum(dif)/n,ci95=[samples[499],samples[19499]],
                exact_sign_p=min(1.,2*sum(comb(d,i) for i in range(min(w,l)+1))/2**d),
                different_programs=sum(x['chosen_sha'][left]!=x['chosen_sha'][right] for x in rows))


def grade():
    verify("input-seal.json")
    verify("decision-seal.json")
    roster=read("roster.json"); panel=read("panel.json.gz"); calls=read("calls.json.gz"); picks=read("decisions.json.gz")
    raw=urlopen(old.URL,timeout=30).read()
    assert digest(raw)==roster["raw_sha256"]
    author={v["task_id"]:v for v in map(json.loads,raw.splitlines()) if v["task_id"] in set(roster["selected"])}
    rows=[]; oracle_counts=Counter()
    for c in panel:
        q=c["id"]; r=author[q]; p=picks[q]; tc=r["test"]
        src={k:patch(c,calls[q][k]["text"])[0] for k in ("A","B")}
        assert {k:digest(s) if s else None for k,s in src.items()}==p["candidate_sha"]
        src["original"]=c["source"]
        src["reference"]=(r["declaration"].rstrip()+"\n"+r["canonical_solution"].rstrip()+"\n").lstrip("\n")
        outcomes={}
        for s in dict.fromkeys(src.values()):
            outcomes[s]=(safe69.sandbox(dict(source=s,entry=c["entry"],suite=tc)) if s else dict(status="invalid_edit"))
        chosen=dict(**p["choices"],original="original",reference="reference")
        sha={k:digest(src[a]) if src[a] else None for k,a in chosen.items()}
        success={k:outcomes[src[a]].get("passed",False) for k,a in chosen.items()}
        success["oracle_pair"]=success["A"] or success["B"]
        oracle_counts[int(success["A"])+int(success["B"])]+=1
        rows.append(dict(id=q,candidate_outcomes={k:outcomes[s] for k,s in src.items()},chosen_sha=sha,
                         success=success,indices=p["indices"],choices=chosen,differences=p["differences"],official_sha=digest(tc)))
    modes=rows[0]["success"].keys()
    tt={m:sum(r["success"][m] for r in rows) for m in modes}
    sole=[r for r in rows if r["success"]["A"]!=r["success"]["B"]]
    exposed=[r for r in rows if r["differences"]]
    paired={b:{"all":contrast(rows,"disagreement",b),"observable_disagreement":contrast(exposed,"disagreement",b)}
            for b in ("chronological","hash","first_valid","A")}
    recs=[o for c in calls.values() for o in c.values()]
    n=sum(bool(p["available"]) for p in picks.values())
    status=Counter()
    for p in picks.values():
        a,b=p["candidate_sha"].values()
        label="neither" if not a and not b else "one" if not a or not b else "identical" if a==b else "distinct"
        status[label]+=1
    return rows,dict(n=len(rows),full=tt,oracle_histogram=dict(sorted(oracle_counts.items())),sole_correct_n=len(sole),
        sole_correct_selected={m:sum(r["success"][m] for r in sole) for m in modes},paired=paired,
        pair_status=dict(status),at_least_one_common=n,fully_observable=sum(len(picks[c["id"]]["available"])==len(c["probes"]) for c in panel),
        any_public_disagreement=len(exposed),invariant_among_common=n-len(exposed),
        distinct_indices={m:sum(p["indices"]["disagreement"]!=p["indices"][m] for p in picks.values()) for m in ("chronological","hash")},
        n_model_calls=len(recs),n_tokens_in=sum(x["n_input"] for x in recs),n_tokens_out=sum(x["n_output"] for x in recs),
        in_call_seconds=round(sum(x["elapsed_s"] or 0 for x in recs),3),
        cap_reached=sum(x["cap_reached"] for x in recs),transport_errors=sum(len(x["transport_errors"]) for x in recs),
        measured=sum(p["physical_measurements"] for p in picks.values()),verified=sum(p["physical_verifications"] for p in picks.values()),
        logical_measurements_per_policy=sum(p["logical_probes"] for p in picks.values()),
        public_outcomes_revealed_per_policy={m:sum(p["indices"][m] is not None for p in picks.values()) for m in POLICIES},
        reference_fails=[r["id"] for r in rows if not r["success"]["reference"]],
        official_out_of_scope=sorted({r["id"] for r in rows if any(v["status"]=="unapproved_suite" for v in r["candidate_outcomes"].values())}))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    rows,summary=grade()
    # JSON object keys are strings on disk.
    summary=json.loads(json.dumps(summary))
    if args.verify: assert summary==read("results.json") and rows==read("case-results.json.gz")
    else:
        save("case-results.json.gz",rows)
        save("results.json",summary)
    print(summary["full"],summary["pair_status"])
