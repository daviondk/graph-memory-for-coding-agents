"""Grade sealed predictions with unmodified author assertions on the withheld parameter rows."""
from collections import Counter
import json
from math import comb
from unittest.mock import patch
from design68 import HERE,MODES,content,grader,h,read,save,witnesses

def measure(q,record,baseline,cache):
    path=record["chosen"]; edit=record["edit"]
    candidate=None;status="absent"
    if path:
        candidate,status=grader.apply(content(path).decode("utf8"),edit)
    if candidate is None:
        score=baseline
    else:
        key=h(path+"\0"+candidate)
        if key not in cache:cache[key]=grader.run_hidden(q,path,candidate)
        score=cache[key]
    return dict(chosen=path,correct_file=path=="python_programs/"+q["id"]+".py",status=status,hidden=score,
                solved=bool(not baseline["pass_all"] and score["pass_all"] and candidate is not None))

def compare(a,b,rows):
    ds=[int(v[a]["solved"])-int(v[b]["solved"]) for v in rows]
    n=sum(d!=0 for d in ds);w=ds.count(1);l=ds.count(-1)
    p=min(1.,2*sum(comb(n,k) for k in range(min(w,l)+1))/2**n) if n else 1.
    return dict(wins=w,losses=l,ties=ds.count(0),delta=sum(ds)/len(ds),exact_sign_p=p)

def main():
    seal=read(HERE/"seal.json")
    assert all(h((HERE/f).read_bytes())==v for f,v in seal["files"].items())
    roster=read(HERE/"roster.json");raw=read(HERE/"decisions.json");calls=read(HERE/"calls.json")
    assert set(raw)=={q["id"] for q in roster["tasks"]}
    out={}; cost=Counter();reads=Counter();n_probe=0; different=0
    for q in roster["tasks"]:
        sid=q["id"];r=raw[sid];events=r["events"]
        initial=r["first"]
        if initial["chosen"]:
            assert len(events)==2
            n_probe+=2*(2 if initial["applied"]=="applied" else 1)
        cache={}
        with patch.object(grader,"HERE",HERE):
            baseline=grader.run_hidden(q)
            modes={"first":measure(q,initial,baseline,cache)}
            for m,arm in r["arms"].items():
                assert arm["shown"]==[x["index"] for x in witnesses(events,m)] if events else not arm["shown"]
                modes[m]=measure(q,arm,baseline,cache)
                cost[m]+=calls[arm["choice_call"]]["n_input"]
                reads[m]+=arm["source_bytes"]
        gross=[r["arms"][m]["edit_call"] for m in MODES]
        assert len({calls[r["arms"][m]["choice_call"]]["n_input"] for m in MODES})==1
        assert len({calls[c]["n_input"] for c in gross if c})<=1
        different+=r["arms"]["witness"]["shown"]!=r["arms"]["recent"]["shown"]
        out[sid]=dict(baseline=baseline,modes=modes,distinct_changed_workspaces=len(cache))
    summaries={}
    for m in ("first",*MODES):
        d=[r["modes"][m] for r in out.values()]
        summaries[m]=dict(n=len(d),located=sum(v["correct_file"] for v in d),solved=sum(v["solved"] for v in d),
                          applied=sum(v["status"]=="applied" for v in d),all_pass=sum(v["hidden"]["pass_all"] for v in d),
                          errors=dict(Counter(v["status"] for v in d)))
    rows=[v["modes"] for v in out.values()]
    pairs=(("witness","recent"),("witness","all"),("witness","none"),("all","none"),("recent","none"),("none","first"),("witness","first"))
    physical=dict(n=len(calls),by_stage=dict(Counter(v["stage"] for v in calls.values())),
                  input_tokens=sum(v["n_input"] for v in calls.values()),output_tokens=sum(v["n_output"] for v in calls.values()),
                  elapsed_s=round(sum(v["elapsed_s"] or 0 for v in calls.values()),6),
                  transport_errors=sum(len(v["transport_errors"]) for v in calls.values()))
    results=dict(tasks=out,baseline_green=sum(v["baseline"]["pass_all"] for v in out.values()),summary=summaries,
                 paired={a+"-"+b:compare(a,b,rows) for a,b in pairs},physical=physical,
                 public_executions=n_probe,read_bytes_second=reads,choice_tokens_second=cost,unequal_evidence_ids=different)
    save(HERE/"results.json",results);print(summaries,results["paired"]["witness-recent"])
if __name__=="__main__":
    main()
