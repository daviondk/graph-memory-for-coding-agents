"""Evaluate the frozen k=3, width=16 problem at every observed search in three panels."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
from solve import adversarial,adversarial_free_latest,choose,options

HERE=Path(__file__).resolve().parent
DATA=HERE.parent/"reachability"
FILES={"SWEContextBench":"swe","MiMo_first":"mimo","MiMo_heldout":"new-mimo"}
K=3;WIDTH=16

def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)

def save(p,obj,verify):
    raw=(json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert json.loads(raw)==read(p),p.name
    else:
        p.write_bytes(gzip.compress(raw,mtime=0) if p.suffix==".gz" else raw)

def panel(bank):
    cases={};totals=Counter();hist=Counter();examples=[];gap_example=None
    for ep,series in sorted(bank.items()):
        assert sorted(set(e[0] for e in series))==[e[0] for e in series]
        totals["source_episodes"]+=1
        totals["nonempty_episodes"]+=bool(series)
        for end in range(1,len(series)+1):
            events=series[max(0,end-WIDTH):end]
            candidates=sorted({p for _,_,paths in events for p in paths})
            totals["windows"]+=1;totals["candidate_window_file_pairs"]+=len(candidates)
            totals["max_window"]=max(totals["max_window"],len(events))
            rows={}
            for p in candidates:
                opts=options(events,p,K)
                if not opts:
                    continue
                chosen=choose(opts);length={m:len(s) for m,s in chosen.items()}
                assert length["exact"]<=length["greedy"]<=length["canonical"]
                for key in length:
                    totals[key+"_event_references"]+=length[key]
                totals["reachable_pairs"]+=1
                totals["strict_savings_vs_canonical"]+=length["exact"]<length["canonical"]
                totals["strict_savings_vs_greedy"]+=length["exact"]<length["greedy"]
                gap=length["greedy"]-length["exact"]
                if gap_example is None or gap>gap_example["gap"]:
                    gap_example=dict(episode=ep,end=end,file=p,gap=gap,chosen=chosen)
                totals["max_greedy_gap"]=max(totals["max_greedy_gap"],gap)
                totals["feasible_latest_pairs"]+=len(opts)
                for opt in opts:
                    gap_j=len(opt["greedy"])-len(opt["exact"])
                    totals["fixed_latest_greedy_worse"]+=gap_j>0
                    totals["fixed_latest_max_gap"]=max(totals["fixed_latest_max_gap"],gap_j)
                hist[length["exact"]]+=1
                if length["exact"]>=2 and len(examples)<3 and all(ex["episode"]!=ep for ex in examples):
                    examples.append(dict(episode=ep,end=end,file=p,chosen=chosen,events=events))
                rows[p]=dict(**chosen,by_latest=opts)
            cases[f"{ep}|{end}"]=rows
    return cases,dict(counts=dict(totals),optimal_length=dict(hist),mean_length={
        m:totals[m+"_event_references"]/totals["reachable_pairs"] for m in ("canonical","greedy","exact")},
        examples_need_multiple=examples,worst_free_latest=gap_example)

def main(verify):
    raw={};summary={};inputs={}
    for tag,n in FILES.items():
        path=DATA/(n+".json.gz");raw[tag],summary[tag]=panel(read(path))
        inputs[tag]=dict(file=path.relative_to(HERE.parent).as_posix(),sha256=sha256(path.read_bytes()).hexdigest())
        print(tag,summary[tag]["counts"],summary[tag]["optimal_length"],flush=True)
    save(HERE/"inputs.json",inputs,verify);save(HERE/"certificates.json.gz",raw,verify)
    save(HERE/"results.json",summary,verify);save(HERE/"counterexample.json",adversarial(),verify)
    save(HERE/"free-latest-counterexample.json",adversarial_free_latest(),verify)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
