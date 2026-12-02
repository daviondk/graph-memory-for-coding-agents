"""Exact replacement cost of keeping sources from a cheapest explanation of second place."""
from collections import Counter, defaultdict
from functools import reduce
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round75/prior"))
from scope import bitmap, key, policies, prepare, reference, windows


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def save(name,value,verify):
    path=HERE/name
    raw=(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify: assert (gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes())==raw,name
    else: path.write_bytes(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


def bits(mask):
    while mask:
        bit=mask&-mask
        yield bit
        mask^=bit


def subset_table(elements):
    values=[0]
    for e in elements:values += [s|e for s in values]
    return values


def encode_weights(events,groups):
    weights=[sum(len(row) for i,(_,row) in enumerate(events) if group>>i&1) for group in groups]
    assert all(w>0 for w in weights)
    costs=[0]
    for w in weights:costs += [v+w for v in costs]
    return weights,costs


def best_by_pins(witnesses,cost):
    order=lambda mask:(cost[mask],mask.bit_count(),mask)
    base=min(witnesses,key=order)
    axes=list(bits(base))
    projected=subset_table(axes)
    compress={mask:i for i,mask in enumerate(projected)}
    exact=[None]*len(projected)
    for mask in witnesses:
        kept=compress[base&~mask]
        old=exact[kept]
        if old is None or order(mask)<order(old):exact[kept]=mask
    classes=sum(m is not None for m in exact)
    # After processing dimension j, each cell represents both choices on j and
    # every already processed dimension. Missing cells denote infeasibility.
    comparisons=0
    for j in range(len(axes)):
        bit=1<<j
        for i in range(len(exact)):
            if i&bit:continue
            candidate=exact[i|bit]
            comparisons+=1
            if candidate is not None and (exact[i] is None or order(candidate)<order(exact[i])):exact[i]=candidate
    assert exact[0]==base
    return base,projected,exact,classes,comparisons


def census():
    for w in windows():
        for mode,fixed,groups in policies(w):
            yield "claude",list(key(w,mode)),w["task"],w["session"],w["events"],fixed,groups,None
    for w in read(EXP/"graph_memory_round75/transfer/roster.json.gz"):
        yield w["family"],[w["key"]],w["task"],w["task"],w["events"],w["fixed"],w["groups"],[w["target"]]


def run():
    old={tuple(w["window"]):{r[0]:r[2] for r in w["rows"]} for w in read(EXP/"graph_memory_round76/scale/queries.json.gz")}
    out=[]
    totals=defaultdict(Counter)
    scopes=defaultdict(lambda:defaultdict(lambda:[set(),set()]))
    chosen=None
    for fam,window,task,session,events,fixed,groups,targets in census():
        totals[fam]["policy_windows"]+=1
        weights,cost=encode_weights(events,groups)
        full=len(cost)-1
        # The two producers independently calculate rank, integer ties and file presence.
        maps=bitmap(events,fixed,groups)
        ranked=defaultdict(list)
        prepared=prepare(events)
        for mask,removed in enumerate(subset_table(groups)):
            ordered=reference(prepared,((1<<len(events))-1)^removed)
            if len(ordered)>1:ranked[ordered[1]].append(mask)
        addresses=targets if targets is not None else sorted(maps)
        rows=[]
        totals[fam]["enumerated_worlds"]+=len(cost)
        for p in addresses:
            counts=Counter(queries=1)
            outcomes={}
            witness_bits=maps.get(p,0)
            witnesses=[full^(b.bit_length()-1) for b in bits(witness_bits)]
            gold=ranked.get(p,[])
            assert sorted(witnesses)==gold
            if not witnesses:
                counts["unreachable"]=1
                if fam=="claude":assert old[tuple(window)][p] is None
            else:
                base,pins,answers,classes,steps=best_by_pins(witnesses,cost)
                if fam=="claude":assert base==old[tuple(window)][p]
                if not base:
                    counts["already_second"]=1
                else:
                    counts["changeable"]=1
                    counts["witnesses"]=len(witnesses)
                    counts["signature_classes"]=classes
                    counts["all_pin_queries"]=len(pins)
                    counts["superset_steps"]=steps
                    counts["direct_filter_tests"]=len(pins)*len(gold)
                    counts["max_pins_in_one_base"]=base.bit_count()
                    kinds={}
                    for pin,answer in zip(pins,answers):
                        control=min((m for m in gold if not m&pin),key=lambda m:(cost[m],m.bit_count(),m),default=None)
                        assert answer==control
                        if answer is None:kind="impossible"
                        elif cost[answer]==cost[base]:kind="free"
                        else:kind="surcharge"
                        kinds[pin]=kind
                        if pin.bit_count()==1:
                            counts["single_"+kind]+=1
                            if kind=="surcharge":counts["single_surcharge_mentions"]+=cost[answer]-cost[base]
                    for j,axis in enumerate(pins):
                        if axis.bit_count()!=2:continue
                        if all(kinds[v]=="free" for v in bits(axis)):
                            counts["individually_free_pairs"]+=1
                            counts["joint_"+kinds[axis]]+=1
                    for label in ("single_free","single_impossible","single_surcharge","joint_impossible","joint_surcharge"):
                        if counts[label]:
                            counts["queries_with_"+label]=1
                            scopes[fam][label][0].add(task)
                            scopes[fam][label][1].add(str(session))
                    rows.append([p,base,answers])
                    if fam=="claude":
                        priority=(0 if counts["joint_impossible"] else 1 if counts["joint_surcharge"] else 2,
                                  -sum(counts[k]>0 for k in ("single_free","single_surcharge","single_impossible")),
                                  tuple(window),p)
                        if chosen is None or priority<chosen[0]:
                            chosen=(priority,dict(window=window,task=task,target=p,events=events,fixed=fixed,groups=groups,
                                                   weights=weights,base=base,pins=pins,answers=answers))
            m=counts.pop("max_pins_in_one_base",0)
            totals[fam].update(counts)
            totals[fam]["max_pins_in_one_base"]=max(totals[fam]["max_pins_in_one_base"],m)
        if rows:out.append(dict(family=fam,window=window,task=task,groups=len(groups),rows=rows))
    assert totals["claude"]["queries"]==30071 and totals["claude"]["changeable"]==3434
    assert totals["moatless"]["queries"]==138 and totals["codestory"]["queries"]==10
    scopes={f:{label:dict(tasks=len(v[0]),sessions=len(v[1])) for label,v in m.items()} for f,m in scopes.items()}
    return out,dict(panels=totals,scope_counts=scopes,external_session_unit="distinct task chains grouped by task",
                    row_fields=["target","canonical_removed_mask","answer_by_compressed_pin_mask"]),chosen[1]


if __name__=="__main__":
    rows,summary,example=run()
    verify="--verify" in sys.argv
    for path,val in [("answers.json.gz",rows),("summary.json",summary),("example.json",example)]:save(path,val,verify)
    for k,v in summary["panels"].items():print(k,dict(v))
