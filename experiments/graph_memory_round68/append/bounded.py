"""Descriptive stronger controls using one extra eligible-length integer per retained event."""
import argparse
from collections import Counter
from memory import Event,choice,family,memberships,winner_state
from replay import DATA,HERE,load,write
from stream import OnlineWindow


def example(old,hot,incoming,width,queries):
    all_events=tuple(old)+(incoming,)
    partial=hot+(incoming,)
    differences=[]
    for active in family(all_events):
        a,b=(choice(m,active,width) for m in (all_events,partial))
        if a!=b:
            differences.append(dict(active_ids=sorted(active),full=a,blind=b))
    if not differences:
        return None
    def describe(events):
        return [dict(id=e.id,denominator=e.denominator,positions_and_addresses=list(e.entries)) for e in events]
    return dict(width=width,original=describe(old),compressed=describe(hot),incoming=describe([incoming]),
                consulted=dict((str(p),list(v)) for p,v in queries),errors=differences)


def assess(olds,incoming,width):
    reader=OnlineWindow(width,True)
    for event in olds:
        reader.append(event)
    hot=reader.hot
    assert hot==winner_state(olds,width)
    old_count=memberships(olds)
    sizes=[len(e.entries) for e in olds]
    gaps=[size-len(e.entries) for size,e in zip(sizes,hot,strict=True)]
    gaps_at=[j for j,gap in enumerate(gaps) if gap]
    seen={p for e in hot for _,p in e.entries}
    x={p for _,p in incoming.entries}
    need=bool(width and x-seen and gaps_at)
    probes=reader.append(incoming)
    assert reader.hot==winner_state(olds+(incoming,),width)
    assert len(probes)==(len(x-seen) if need else 0)
    return dict(extra_eligible_length_integers=len(olds),cold_full_index_old_memberships=old_count,
                incoming_cold_membership_writes=len(incoming.entries),full_union_hot=memberships(hot),
                width_zero=width==0,has_unknown_memberships=bool(gaps_at),lookups_needed=need,
                cold_probes=len(probes),probe_misses=sum(not posting for _,posting in probes),
                cold_postings=sum(len(posting) for _,posting in probes),
                scan_gap_event_bodies=sum(sizes[j] for j in gaps_at) if need else 0,
                scan_disjoint_tail_memberships=sum(gaps) if need else 0),example(olds,hot,incoming,width,probes)


def main(verify):
    raw=load(HERE/"cases.json.gz")
    report={};first=None
    for dataset,folder in (("Claude",DATA/"claude"),("SWE",DATA)):
        data=load(folder/"bank.json.gz")
        for col,kind in enumerate(("fresh","retained")):
            name=dataset+"_"+kind
            scored={(r["trace"],r["step"]):r for r in raw[name]}
            totals={"states":Counter(),"versions":Counter()}
            for trace,stream in sorted(data.items()):
                for row in stream:
                    case=scored.get((trace,row[0]))
                    if not case:
                        continue
                    width=case["stats"]["width"]
                    events=tuple(Event.from_list(*e) for e in row[5+col])
                    stats,bad=assess(events[:-1],events[-1],width)
                    assert stats["cold_postings"]==case["stats"]["address_union_returned_edges"]
                    assert bool(bad)==bool(case["errors"]["blind_union"]["any"])
                    for scope in (("states","versions") if case["version"] else ("states",)):
                        totals[scope].update(stats)
                        totals[scope]["count"]+=1
                    if bad and name=="Claude_retained" and first is None:
                        first=dict(panel=name,trace=trace,step=row[0],source=row[1],**bad)
            report[name]={k:dict(v) for k,v in totals.items()}
    assert first
    write(HERE/"bounded.json",report,verify)
    write(HERE/"example.json",first,verify)
    print(report["Claude_retained"]["versions"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
