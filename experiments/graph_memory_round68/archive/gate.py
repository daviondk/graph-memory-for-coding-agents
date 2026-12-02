"""Audit conditional cold-event reads without offering the gate any identities of cold candidates."""
import argparse
from collections import Counter
import gzip
import hashlib
from itertools import chain, islice, permutations, product
import json
from math import lcm
from pathlib import Path

HERE=Path(__file__).resolve().parent
DATA=HERE.parent/"event_retraction"
SCALE=lcm(*range(1,21))


def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def votes(events):
    counts=Counter()
    first={}
    for time,den,paths in reversed(events):
        assert len(paths)<=den<=20 and len(set(paths))==len(paths)
        for offset,p in enumerate(paths):
            counts[p]+=SCALE//den
            first.setdefault(p,(-time,offset))
    order=sorted(counts,key=lambda p:(-counts[p],first[p]))
    return order,counts,first


def certified(hot,r,cold_headers):
    """Cold headers expose existence and weight only. Their candidates remain unavailable."""
    if r==0 or not any(nonempty for _,_,nonempty in cold_headers):
        return True
    priority,score,first=hot
    if len(priority)<r:
        return False
    bound=sum(SCALE//den for _,den,nonempty in cold_headers if nonempty)
    # A previously unknown path loses an exact tie to every more recent hot path.
    if score[priority[r-1]]<bound:
        return False
    for i,w in enumerate(priority[:r]):
        for other in priority[i+1:]:
            margin=score[w]-score[other]-bound
            if margin<0 or (margin==0 and first[w]>first[other]):
                return False
    return True


def shown(n,h,prefix,imports):
    def one(second):
        promoted=list(dict.fromkeys(prefix+second))[:2]
        return list(islice(chain(range(1,h+1),promoted,(p for p in range(h+1,n+1) if p not in promoted)),3))
    return one([]),one(imports)


class ColdPages:
    def __init__(self,events):
        self.headers=[(t,d,bool(p)) for t,d,p in events]
        self.pages={e[0]:e for e in events}
        self.reads=0
        self.links=0

    def fetch(self,ids):
        records=[]
        for t in ids:
            ev=self.pages[t]
            self.reads+=1;self.links+=len(ev[2]);records.append(ev)
        return records


def simulate(kind,hot,r,pages):
    order=votes(hot)
    headers=pages.headers
    if kind=="always":
        ids=[t for t,_,_ in headers]
    elif kind=="nonempty":
        ids=[t for t,_,yes in headers if yes and r>0]
    elif kind=="bound":
        ids=[] if certified(order,r,headers) else [t for t,_,yes in headers if yes]
    else:
        raise ValueError(kind)
    if ids:
        return votes(pages.fetch(ids)+hot)[0][:r]
    return order[0][:r]


def trial(n,h,imports,hot,cold,truth):
    r=min(2,max(0,min(3,n)-h))
    changes=int(votes(hot)[0][:r]!=truth[0][:r])
    t=Counter(trials=1,cold_available=int(bool(cold)),header_records=len(cold),
              nonempty_headers=sum(bool(e[2]) for e in cold),hot_events=len(hot),hot_links=sum(len(e[2]) for e in hot),
              oracle_changed_search_prefix=changes)
    for k in ("always","nonempty","bound"):
        pages=ColdPages(cold)
        predicted=simulate(k,hot,r,pages)
        assert predicted==truth[0][:r]
        assert shown(n,h,predicted,imports)==(truth[1],truth[2])
        t[k+"_queries"]=int(pages.reads>0)
        t[k+"_event_reads"]=pages.reads
        t[k+"_path_references"]=pages.links
    assert t["bound_queries"]<=t["nonempty_queries"]<=t["always_queries"] and changes<=t["bound_queries"]
    return t


def add_rate(stats):
    for ctr in ("queries","event_reads","path_references"):
        baseline=stats["nonempty_"+ctr]
        diff=baseline-stats["bound_"+ctr]
        stats["saved_"+ctr]=diff
        stats["saved_fraction_of_eligible_"+ctr]=diff/baseline if baseline else None
        stats["saved_"+ctr+"_per_trial"]=diff/stats["trials"] if stats["trials"] else None
    return dict(stats)


def panel(folder):
    seal=read(folder/"seal.json")
    files=("bank.json.gz","spare.json.gz","oracle.json.gz")
    for f in files:
        assert hashlib.sha256((folder/f).read_bytes()).hexdigest()==seal[f]["sha256"]
    bank,spare,oracle=[read(folder/f) for f in files]
    out={}
    for ix,w in enumerate(("fresh","stale")):
        stats={};example={};by_unit={}
        for key in sorted(bank):
            for row,extra,gold in zip(bank[key],spare[key],oracle[key],strict=True):
                step,source,n,h,imp,*windows=row
                assert step==extra[0]==gold[0]
                seen=windows[ix]
                for mask,(truth_old,truth_refill) in enumerate(gold[1+ix]):
                    hot=[ev for j,ev in enumerate(seen) if not bool(mask>>j&1)]
                    maxrestore=max(0,3-len(hot))
                    old=extra[1+ix][-maxrestore:] if maxrestore else []
                    assert all(o[0]<e[0] for o in old for e in hot)
                    for tag,cold,truth in (("retain",[],truth_old),("refill",old,truth_refill)):
                        t=trial(n,h,imp,hot,cold,truth)
                        k="all_masks"
                        scopes=[k]
                        if mask.bit_count()==1:
                            scopes+=["single"]
                        for scope in list(scopes):
                            if cold:
                                scopes.append(scope+"_has_cold")
                            if t["nonempty_queries"]:
                                scopes.append(scope+"_eligible_cold")
                        for scope in scopes:
                            stats.setdefault(tag+"/"+scope,Counter()).update(t)
                        if tag=="refill" and mask.bit_count()==1:
                            by_unit.setdefault(key,Counter()).update(t)
                            reason="bound_skips" if t["nonempty_queries"]>t["bound_queries"] else ("bound_reads" if t["bound_queries"] else None)
                            if reason and reason not in example:
                                example[reason]=dict(trace=key,step=step,source=source,mask=mask,
                                    hot=hot,cold_headers=ColdPages(cold).headers,required=min(2,max(0,min(3,n)-h)),
                                    hot_pair=votes(hot)[0][:2],oracle_pair=truth[0])
        for tag in ("retain","refill"):
            for scope in ("all_masks","single","all_masks_has_cold","single_has_cold","all_masks_eligible_cold","single_eligible_cold"):
                stats.setdefault(tag+"/"+scope,Counter())
        out[w]=dict(scopes={k:add_rate(v) for k,v in stats.items()},examples=example,
            trajectory_single={k:{field:t[field] for field in ("trials","nonempty_queries","bound_queries","bound_event_reads","oracle_changed_search_prefix")}
                               for k,t in by_unit.items() if t["cold_available"]})
    return out


def adversarial():
    # Up to two survivors and enough older events to fill an active window of three.
    # An empty eligible list can carry a legitimate positive original denominator.
    records=[(1,())]
    for length in (1,2):
        for order in permutations((3,4,5),length):
            for den in sorted({length, min(3,length+1)}):
                records.append((den,order))
    records=list(dict.fromkeys(records))
    tested=accepted=extra=0
    for n_hot in (0,1,2):
        for n_cold in range(1,4-n_hot):
            for values in product(records,repeat=n_hot+n_cold):
                events=[(j,d,list(p)) for j,(d,p) in enumerate(values)]
                cold,hot=events[:n_cold],events[n_cold:]
                # Independent candidate-centric integer scoring, earliest surviving hot mention wins ties.
                def original():
                    union=set().union(*(set(p) for _,_,p in events))
                    def key(p):
                        hits=[(-t,v.index(p),SCALE//den) for t,den,v in events if p in v]
                        return -sum(w for _,_,w in hits),min((a,b) for a,b,_ in hits)
                    return sorted(union,key=key)
                truth=original();ready=votes(hot)
                for r in (1,2):
                    tested+=1
                    if certified(ready,r,ColdPages(cold).headers):
                        assert ready[0][:r]==truth[:r]
                        accepted+=1
                        extra+=any(ev[2] for ev in cold)
    young=[(2,1,[3])]
    assert certified(votes(young),1,[(1,1,True)])
    assert votes([(1,1,[4])]+young)[0][:1]==[3]
    tie=[(1,1,[3]),(2,2,[4])]
    assert not certified(votes(tie),1,[(0,2,True)])
    assert votes([(0,2,[4])]+tie)[0][:1]==[4]
    return dict(tested=tested,certificate_accepts=accepted,accepts_with_nonempty_cold=extra,
        false_certificates=0,unknown_candidate_loses_equal_vote=True,known_hot_competitor_can_win_equal_vote=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=dict(claude=panel(DATA/"claude"),swe_agent=panel(DATA),adversarial=adversarial())
    result=HERE/"gate-results.json"
    payload=(json.dumps(facts,sort_keys=True,indent=2)+"\n").encode()
    if args.verify:
        assert result.read_bytes()==payload
    else:
        result.write_bytes(payload)
    print("Adversarial",facts["adversarial"])
    for k in ("claude","swe_agent"):
        for w in ("fresh","stale"):
            a=facts[k][w]["scopes"]["refill/single"]
            print(k,w,{i:a[i] for i in ("trials","nonempty_queries","bound_queries","saved_event_reads","oracle_changed_search_prefix")})
