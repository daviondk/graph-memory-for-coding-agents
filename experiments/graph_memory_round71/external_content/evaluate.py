"""Reconcile two address projections at shared event boundaries."""
from collections import Counter
import sys
from project2 import HERE,load,store
from measure import summarize,screen


def different(a,b):
    a1,a2=set(a["safe1"]),set(a["safeall"])
    b1,b2=set(b["safe1"]),set(b["safeall"])
    return dict(front=a["front"]!=b["front"],safe1=a1!=b1,safeall=a2!=b2,gap=(a1-a2)!=(b1-b2))


def main(verify):
    bank=load(HERE/"events.json.gz")
    meta=load(HERE/"roster.json.gz")
    roster={s:(meta[s]["task"],meta[s]["project"]) for s in bank}
    out={}
    rows={}
    for mode in ("clean","expanded"):
        seqs={s:v[mode] for s,v in bank.items()}
        for horizon in (9,16):
            info,rows[f"{mode}/H{horizon}"]=summarize(seqs,roster,horizon)
            out[f"{mode}/H{horizon}"]=info
        h9,h16=rows[f"{mode}/H9"],rows[f"{mode}/H16"]
        counts=Counter()
        tasks=set()
        for s in seqs:
            for old,new in zip(h9[s],h16[s],strict=True):
                counts["endpoints"]+=1
                d=different(old,new)
                counts.update(d)
                if any(d.values()):
                    tasks.add(roster[s][0])
        out[mode+"/horizon_contrast"]=dict(counts,affected_tasks=len(tasks))
    for horizon in (9,16):
        counts=Counter()
        new=Counter()
        unit={}
        for s in bank:
            a={e[0]:r for e,r in zip(bank[s]["clean"],rows[f"clean/H{horizon}"][s],strict=True)}
            b={e[0]:r for e,r in zip(bank[s]["expanded"],rows[f"expanded/H{horizon}"][s],strict=True)}
            assert a.keys()<=b.keys()
            for t in a:
                counts["paired"]+=1
                d=different(a[t],b[t])
                counts.update(d)
                for k,v in d.items():
                    if v:
                        unit.setdefault(k,set()).add(roster[s][0])
            for t in b.keys()-a.keys():
                z=b[t]
                new.update(dict(endpoints=1,initial=len(z["front"]),safe_one=len(z["safe1"]),safe_all=len(z["safeall"]),
                                loss_windows=z["safe1"]!=z["safeall"],loss_files=len(z["safe1"])-len(z["safeall"])))
        out["paired_H"+str(horizon)]=dict(counts=dict(counts),changed_tasks={k:len(v) for k,v in unit.items()},new_ends=dict(new))
    outcomes=Counter()
    parser=Counter()
    for s in bank:
        v=meta[s]
        outcomes["matched" if v["evaluation_matches_selected"] is True else "unmatched_or_unknown"]+=1
        outcomes["resolved_"+str(v["resolved"])]+=1
        parser.update(v["content"])
    out["observed_task_outcomes"]=dict(outcomes)
    out["content_extraction"]=dict(parser)
    store("rows.json.gz",rows,verify)
    store("results.json",out,verify)
    print(out["clean/H16"]["counts"],out["expanded/H16"]["counts"],out["expanded/horizon_contrast"],out["paired_H16"])


if __name__=="__main__":
    main("--verify" in sys.argv)
