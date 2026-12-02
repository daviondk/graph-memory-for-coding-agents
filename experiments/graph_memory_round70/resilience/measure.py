"""Minimum number of optional votes against which each current top-k file remains visible."""
import argparse
from collections import Counter
from itertools import combinations
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"pinned"))
from data import R69,read,save
from rank import ranking
from fixtures import fixed


def panels():
    for label,path in (("swe",R69/"reachability/swe.json.gz"),("swe-agent",R69/"transfer/swe-agent.json.gz")):
        rows=[]
        for sid,seq in sorted(read(path).items()):
            for end in range(1,len(seq)+1):
                win=seq[max(0,end-16):end]
                rows.append((sid,win[-1][0],win,1<<(len(win)-1),3))
        yield label,rows
    traces=read(HERE.parent/"pinned/episodes.json.gz")
    mixed=[]
    for state in read(HERE.parent/"pinned/reads.json.gz"):
        if "mixed" not in state["strata"]:
            continue
        sid=state["session"]
        win=[ev for ev in traces[sid]["search"] if ev[0]<state["cutoff"]][-16:]
        assert [x[0] for x in win]==state["source_steps"]
        mask=state["methods"]["read"]["mask"]
        assert 0<mask<(1<<len(win))-1
        mixed.append((sid,state["cutoff"],win,mask,3))
    assert len(mixed)==47
    yield "mixed",mixed
    yield "fixed",[(sid,len(es),[[i,d,list(ps)] for i,(d,ps) in enumerate(es)],m,k) for sid,es,m,k in fixed()]


def evaluate(events,mandatory,k):
    n=len(events)
    all_on=(1<<n)-1
    cache={}
    def top(mask):
        if mask not in cache:
            cache[mask]=ranking(events,mask,k)
        return cache[mask]
    original=top(all_on)
    rows=[]
    considered=0
    for p in original:
        support=sum(1<<j for j,(_,fs) in enumerate(events) if p in fs)
        optional=[j for j in range(n) if support&(1<<j) and not mandatory&(1<<j)]
        absent=support if not support&mandatory else None
        present=None
        for distance in range(1,len(optional)+1):
            for choice in combinations(optional,distance):
                removed=sum(1<<j for j in choice)
                considered+=1
                # With no surviving support the outcome is already known analytically.
                if removed==support:
                    continue
                if p not in top(all_on^removed):
                    present=removed
                    break
            if present is not None:
                break
        options=[(m.bit_count(),m) for m in (absent,present) if m is not None]
        minimum=min(options)[1] if options else None
        def proof(mask):
            return None if mask is None else [mask.bit_count(),mask]
        rows.append(dict(file=p,any=proof(minimum),present=proof(present),absent=proof(absent)))
    return rows,dict(actual_unique_ranks=len(cache),legal_masks=1<<(n-mandatory.bit_count()),
                     support_subsets_tested_across_files=considered)


def summarize(output):
    summary={}
    for scope,records in [("all",output),("two_or_more_free",[r for r in output if r["free"]>=2])]:
        hists={op:Counter() for op in ("any","present","absent")}
        a=Counter()
        examples={}
        for r in records:
            a["windows"]+=1
            a["files"]+=len(r["files"])
            a.update(r["counts"])
            different=False
            for x in r["files"]:
                for key in hists:
                    value=x[key]
                    hists[key][str(value[0]) if value else "infinite"]+=1
                val=x["any"]
                if val and val[0]>1:
                    a["safe_one_but_not_unlimited"]+=1
                    different=True
                    examples.setdefault(str(val[0]),dict(episode=r["episode"],endpoint=r["end"],file=x["file"],
                        source_steps=r["source_steps"],mandatory=r["mandatory"],removed=val[1],
                        absent=x["absent"],present=x["present"]))
                a["safe_one"]+=val is None or val[0]>1
                a["safe_unlimited"]+=val is None
                a["either_mechanism"]+=x["present"] is not None and x["absent"] is not None
            a["windows_safe_one_difference"]+=different
        summary[scope]=dict(counts=dict(a),distance={key:dict(h) for key,h in hists.items()},examples=examples)
    return summary


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    all_rows={}
    summary={}
    for name,panel in panels():
        rows=[]
        for sid,end,window,mandatory,k in panel:
            events=tuple((d,tuple(ps)) for _,d,ps in window)
            files,counts=evaluate(events,mandatory,k)
            rows.append(dict(episode=sid,end=end,source_steps=[t for t,_,_ in window],mandatory=mandatory,
                             free=len(window)-mandatory.bit_count(),depth=k,files=files,counts=counts))
        all_rows[name]=rows
        summary[name]=summarize(rows)
        s=summary[name]["all"]
        print(name,s["distance"],dict(s["counts"]),flush=True)
    save(HERE/"rows.json.gz",all_rows,args.verify)
    save(HERE/"results.json",summary,args.verify)
