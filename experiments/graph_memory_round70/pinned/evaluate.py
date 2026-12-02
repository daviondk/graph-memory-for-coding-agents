"""Replay reads and append snapshots causally with pre-fixed mandatory source policies."""
from collections import Counter,defaultdict
from functools import lru_cache
from hashlib import sha256
import sys
from data import HERE,R69,read,save
from rank import allowed_masks,canonical,enumeration,incremental,margins,ranking


@lru_cache(maxsize=4096)
def answers(events,mandatory):
    nums=margins(events,mandatory,3)
    assert nums==canonical(events,mandatory,3)==incremental(events,mandatory,3)==enumeration(events,mandatory,3)
    short=tuple((d,tuple(q for q in paths if q in nums)) for d,paths in events)
    for mask in allowed_masks(len(events),mandatory):
        assert ranking(events,mask,3)==ranking(short,mask,3)
    return frozenset(nums)


def evaluate_reads():
    counters=defaultdict(Counter)
    rows=[]
    for sid,episode in read(HERE/"episodes.json.gz").items():
        reads=episode["reads"]
        events=episode["search"]
        for i,(start,_,target) in enumerate(reads[1:],1):
            earlier=reads[:i]
            assert all(t<start for _,t,_ in earlier)
            observed=[(t,d,tuple(paths)) for t,d,paths in events if t<start][-16:]
            history=tuple((d,paths) for _,d,paths in observed)
            n=len(history)
            all_mask=(1<<n)-1
            by_read=sum(1<<j for j,(after,_,paths) in enumerate(observed)
                        if any(after<a and p in paths for a,_,p in earlier))
            nfixed=by_read.bit_count()
            shuffle=sorted(range(n),key=lambda j:sha256(f"70017/{sid}/{i}/{j}".encode()).digest())
            laws=dict(free=0,read=by_read,recent=((1<<nfixed)-1)<<(n-nfixed),
                      shuffled=sum(1<<j for j in shuffle[:nfixed]),fixed=all_mask)
            strata=["all"]
            if n:
                strata.append("observed")
            if 0<nfixed<n:
                strata.append("mixed")
            if nfixed:
                strata.append("at_least_one_confirmed")
            raw=ranking(history,all_mask,sum(len(ps) for _,ps in history))
            available=set(raw)
            unrestricted=answers(history,0)
            methods={}
            for name,m in laws.items():
                a=answers(history,m)
                assert a<=unrestricted and set(raw[:3])<=a
                same_budget=raw[:len(a)]
                retained=sum(sum(p in a for p in paths) for _,paths in history)
                metrics=dict(queries=1,events=n,mandatory=m.bit_count(),raw_links=sum(len(ps) for _,ps in history),
                             links=retained,files=len(a),reachable_hit=int(target in a),all_files=len(available),
                             support_hit=int(target in available),full_order_hit3=int(target in raw[:3]),
                             matched_rank_hit=int(target in same_budget),
                             pool_only=int(target in a and target not in same_budget),
                             rank_only=int(target not in a and target in same_budget))
                for tag in strata:
                    counters[tag+"/"+name].update(metrics)
                methods[name]=dict(mask=m,files=sorted(a),matched=list(same_budget))
            rows.append(dict(session=sid,cutoff=start,target=target,source_steps=[t for t,_,_ in observed],
                             active_order=list(raw),strata=strata,methods=methods))
    return {k:dict(v) for k,v in counters.items()},rows


def after_search():
    out={}
    for name,file in (("swe",R69/"reachability/swe.json.gz"),("swe-agent",R69/"transfer/swe-agent.json.gz")):
        report=defaultdict(Counter)
        for seq in read(file).values():
            events=[]
            for item in seq:
                t,d,ps=item
                events.append((d,tuple(ps)))
                window=tuple(events[-16:])
                for tag in ["all"]+(["mixed"] if len(window)>=2 else []):
                    for mode,m in (("free",0),("last",1<<(len(window)-1))):
                        a=answers(window,m)
                        report[tag+"/"+mode].update(windows=1,files=len(a),
                                                    links=sum(sum(q in a for q in v) for _,v in window))
        out[name]={k:dict(v) for k,v in report.items()}
    return out


if __name__=="__main__":
    verify="--verify" in sys.argv
    counts,rows=evaluate_reads()
    save(HERE/"reads.json.gz",rows,verify)
    append=after_search()
    save(HERE/"results.json",dict(before_read=counts,after_search=append),verify)
    print({k:v for k,v in counts.items() if k.startswith("mixed")})
    print(append)
