"""Score the published rankings after their Git freeze against committed label digest."""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import random
from acquire import HERE
from prepare import keep


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def metric(rows,method):
    ranks=[r["rank"][method] for r in rows]
    return {"hit"+str(k):sum(x is not None and x<=k for x in ranks) for k in (1,3,5)} | {
        "mrr":sum(1/x for x in ranks if x)/len(ranks) if ranks else None}


def bootstrap(by_session):
    pairs=[(sum(r["delta"] for r in rows),len(rows)) for _,rows in sorted(by_session.items()) if rows]
    if len(pairs)<2:
        return None
    randomizer=random.Random(6901)
    sample=[]
    for _ in range(10000):
        boot=randomizer.choices(pairs,k=len(pairs))
        sample.append(sum(delta for delta,_ in boot)/sum(n for _,n in boot))
    sample.sort()
    return [sample[249],sample[9749]]


def evaluate(work,verify):
    seal=json.loads((HERE/"seal.json").read_bytes())
    for name,value in seal.items():
        src=(work if name=="labels.json.gz" else HERE)/name
        assert hashlib.sha256(gzip.decompress(src.read_bytes())).hexdigest()==value
    predictions=load(HERE/"predictions.json.gz")
    bank=load(HERE/"observations.json.gz")
    labels=load(work/"labels.json.gz")
    costs=load(HERE/"costs.json.gz")
    rows=[]
    model_names=set()
    by_session=defaultdict(list)
    switches=Counter()
    for key in sorted(predictions):
        calls={q["call"]:q for q in predictions[key]}
        assert set(calls)=={c for c,_,_ in labels[key]}
        for call,target,reason in labels[key]:
            q=calls[call]
            t=q["available_at"]
            previously_read={path for time,kind,path in bank[key]["events"] if kind=="read" and time<t}
            ordered=q["ranks"]
            model_names.update(ordered)
            pool=ordered["recency"]
            assert all(set(r)==set(pool) for r in ordered.values())
            ranks={m:(a.index(target)+1 if target and target in a else None) for m,a in ordered.items()}
            hit=lambda method: int(ranks[method] is not None and ranks[method]<=3)
            delta=hit("graph")-hit("recency")
            for m,rank in ordered.items():
                switches[m] += rank[:3]!=pool[:3]
            row={"trace":key,"call":call,"category":bank[key]["category"],"reason":reason,
                 "reachable":bool(target and target in pool),"pool":len(pool),
                 "kind":("censored" if not target else "revisit" if target in previously_read else "novel"),
                 "rank":ranks,"delta":delta}
            rows.append(row)
            by_session[key].append(row)
    fields={"all":rows,"confirmed":[r for r in rows if r["reason"]=="confirmed"],
            "reachable":[r for r in rows if r["reachable"]],
            "novel":[r for r in rows if r["kind"]=="novel"],"revisit":[r for r in rows if r["kind"]=="revisit"],
            "censored":[r for r in rows if r["kind"]=="censored"]}
    sections={group:dict(n=len(part),metrics={m:metric(part,m) for m in sorted(model_names)},
                         wins=sum(r["delta"]>0 for r in part),losses=sum(r["delta"]<0 for r in part))
              for group,part in fields.items()}
    effects={key:sum(r["delta"] for r in rs) for key,rs in by_session.items()}
    macro={m:sum(metric(rs,m)["hit3"]/len(rs) for rs in by_session.values())/len(by_session)
           if by_session else None for m in sorted(model_names)}
    status=Counter(r[-1] for r in load(HERE/"ledger.json.gz"))
    observed=Counter()
    for s in bank.values():
        observed.update(s["counts"])
    info={"sessions":len(labels),"sessions_with_read":len(by_session),"selection":dict(status),
          "observations":dict(observed),"status":dict(Counter(r["reason"] for r in rows)),
          "moved_top3":dict(switches),"sessions_positive":sum(d>0 for d in effects.values()),
          "sessions_negative":sum(d<0 for d in effects.values()),"sessions_equal":sum(d==0 for d in effects.values()),
          "macro_hit3":macro,"primary_diff_ci95":bootstrap(by_session),
          "costs":{k:sum(c[k] for c in costs.values()) for k in ("transition_edges","search_edges","unique_edges","unique_paths")},
          "sessions_with_search_edge":sum(c["search_edges"]>0 for c in costs.values()),
          "sessions_with_transition_edge":sum(c["transition_edges"]>0 for c in costs.values()),
          "groups":sections}
    keep(HERE/"labels.json.gz",labels,verify)
    keep(HERE/"graded.json.gz",rows,verify)
    target=HERE/"results.json"
    if verify:
        assert json.loads(target.read_bytes())==info
    else:
        target.write_text(json.dumps(info,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in info.items() if k!="groups"},indent=2))
    print("All",sections["all"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work",type=Path)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    evaluate(args.work,args.verify)
