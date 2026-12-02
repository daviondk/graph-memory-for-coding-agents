"""One-event append trials at frozen base rankings, compared with released outcomes on original names."""
import argparse
from collections import Counter,defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import sys
from memory import ColdIndex,Event,choice,family,insert,memberships,take,winner_state

HERE=Path(__file__).resolve().parent
DATA=HERE.parent/"event_retraction"
sys.path.insert(0,str(HERE.parent/"incidence"))
from measure import load,ordered,write
from solve import solve

@lru_cache(maxsize=8192)
def minimal(plain,width):
    result=solve(plain,width)
    assert result.exact
    return tuple(tuple(paths) for _,paths in result.events)

def minimum(old,width):
    plain=tuple((e.denominator,tuple(p for _,p in e.entries)) for e in old)
    groups=minimal(plain,width)
    return tuple(take((e,),set(group))[0] for e,group in zip(old,groups,strict=True))

def restored_minimum(old,incoming,width,lookup):
    ids={e.id for e in old}
    W={p for active in family(old) for p in choice(old,active,width)}
    need=W|{p for _,p in incoming.entries}
    entries={e.id:list(e.entries) for e in old}
    if width:
        for p in sorted(need):
            missing=ids-{e.id for e in old if any(v==p for _,v in e.entries)}
            if missing:
                for ident,pos in lookup(p,missing):
                    entries[ident].append((pos,p))
    return tuple(Event(e.id,e.denominator,tuple(sorted(entries[e.id]))) for e in old)+(incoming,)

def trial(events,width,n,keep,imports,official):
    old=events[:-1];incoming=events[-1];W=winner_state(old,width);M=minimum(old,width)
    # Producer side only: neither updater receives the hidden old events.
    cold=ColdIndex(record_queries=True)
    for e in old:
        cold.add(e)
    formed,new_hot=insert(W,incoming,width,cold.lookup);queries=cold.queries.copy();cold.queries.clear()
    strengthened=restored_minimum(M,incoming,width,cold.lookup);minimum_queries=cold.queries.copy()
    baseline=old+(incoming,)
    active_groups=family(events);assert len(active_groups)==len(official)
    assert new_hot==winner_state(baseline,width)  # includes original positions of every vote for every new winner
    assert winner_state(strengthened,width)==new_hot
    variants={"full_hot":baseline,"empty_old":take(old,set())+(incoming,),"blind_minimum":M+(incoming,),
              "blind_union":W+(incoming,),"address_union":formed,"address_minimum":strengthened}
    nold=memberships(old);wset={p for e in W for _,p in e.entries}
    xset={p for _,p in incoming.entries}
    stats=dict(old_events=len(old),old_full_edges=nold,old_union_edges=memberships(W),old_min_edges=memberships(M),incoming_edges=len(xset),
        output_hot_edges=memberships(new_hot),initial_cold_edges=nold,old_fully_retained=int(nold==memberships(W)),
        pruned_old_and_positive_width=int(nold>memberships(W) and width>0),
        new_candidate_outside_W=int(bool(xset-wset)),positive_width=int(width>0),
        old_full_scan_edges=nold,strong_gated_scan_edges=nold if width and (xset-wset) else 0,
        width=width)
    for name,calls in (("address_union",queries),("address_minimum",minimum_queries)):
        stats.update({name+"_probes":len(calls),name+"_probe_misses":sum(not v for _,v in calls),
            name+"_probe_hits":sum(bool(v) for _,v in calls),name+"_returned_edges":sum(len(v) for _,v in calls)})
    errors=defaultdict(Counter)
    for deletion,both in enumerate(official):
        ref=both[0];target=(tuple(ref[0][:width]),tuple(ref[1]),tuple(ref[2]))
        active=active_groups[(len(active_groups)-1)^deletion]
        for name,graph in variants.items():
            search=choice(graph,active,width)
            guess=(search,tuple(ordered(n,keep,search,())),tuple(ordered(n,keep,search,imports)))
            for key,err in zip(("prefix","search_top3","combined_top3"),(a!=b for a,b in zip(guess,target))):
                errors[name][key]+=int(err)
            errors[name]["any"]+=int(guess!=target)
            if name in ("full_hot","address_union","address_minimum"):
                assert guess==target
    stats["masks"]=len(official)
    return stats,{m:dict(v) for m,v in errors.items()},queries

def panel(folder,col):
    names=("bank.json.gz","oracle.json.gz")
    seal=load(folder/"seal.json")
    assert all(sha256((folder/n).read_bytes()).hexdigest()==seal[n]["sha256"] for n in names)
    data,outcome=(load(folder/n) for n in names)
    tally=Counter();totals=defaultdict(Counter);raw=[];distinct=set();distinct_scope=set();duplicates=set()
    for trace,stream in sorted(data.items()):
        previous=None
        for row,official in zip(stream,outcome[trace],strict=True):
            step,source,pool,keep,imports=row[:5];block=row[5+col]
            assert step==official[0]
            key=(source,pool,keep,tuple(imports),tuple((i,d,tuple(p)) for i,d,p in block))
            version=key!=previous;previous=key
            tally["all_states"]+=1
            if len(block)<2:
                continue
            events=tuple(Event.from_list(*e) for e in block)
            width=min(2,max(0,min(3,pool)-keep))
            stats,errs,probes=trial(events,width,pool,keep,imports,official[1+col])
            prefix_ids=tuple(ev.id for ev in events[:-1])
            for p,_ in probes:
                distinct.add((trace,source,prefix_ids,p))
                distinct_scope.add((trace,source,p))
            duplicates.add((key,width))
            raw.append(dict(trace=trace,step=step,version=version,stats=stats,errors=errs,
                            probes=[[p,[k for k,_ in entries]] for p,entries in probes]))
            for scope in (("states","versions") if version else ("states",)):
                tally[scope]+=1
                totals[scope].update({k:v for k,v in stats.items() if k!="width"})
                totals[scope]["width_"+str(width)]+=1
                for m,meters in errs.items():
                    totals[scope][m+"_failed"]+=int(bool(meters["any"]))
                    for k,v in meters.items():
                        totals[scope][m+"_"+k+"_errors"]+=v
    return raw,dict(tally=dict(tally),scopes={k:dict(v) for k,v in totals.items()},distinct_probes_with_window=len(distinct),
                    distinct_probes_per_trace_and_source=len(distinct_scope),distinct_state_signatures=len(duplicates))

def main(verify):
    raw={};out={}
    for dataset,folder in (("Claude",DATA/"claude"),("SWE",DATA)):
        for col,kind in enumerate(("fresh","retained")):
            name=dataset+"_"+kind
            raw[name],out[name]=panel(folder,col)
            x=out[name]["scopes"]["versions"]
            print(name,out[name]["tally"],{k:x[k] for k in ("old_full_edges","old_union_edges","address_union_probes","address_union_returned_edges","blind_minimum_failed","blind_union_failed")})
    write(HERE/"cases.json.gz",raw,verify);write(HERE/"results.json",out,verify)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
