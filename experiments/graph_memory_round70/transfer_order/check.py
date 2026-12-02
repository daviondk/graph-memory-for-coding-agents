"""Verify source identity, repeated mentions, grouping and 2-by-2 guarantees independently."""
from collections import Counter
from math import lcm
import sys
from evaluate import HERE,ROOT,R69,read,save,sources


def original(label):
    if label=="first":
        rows=read(ROOT.parent/"graph_memory_round68/transfer_plan/mimo/events.json.gz")
        return {r["trace"]:sorted((t,paths) for _,t,kind,paths in r["events"] if kind=="list") for r in rows}
    rows=read(R69/"external/observations.json.gz")
    return {trace:[(t,paths) for t,kind,paths in r["events"] if kind=="search"] for trace,r in rows.items()}


def canonical(events):
    ids={}
    return [[t,len(files),[ids.setdefault(f,len(ids)+1) for f in files]] for t,files in events]


def independent(seq):
    unit=lcm(*(d for _,d,_ in seq))
    world_count=1<<(len(seq)-1)
    pin=world_count
    before={f:(-j,i) for j,(_,_,fs) in enumerate(seq) for i,f in enumerate(fs)}
    full_order=None
    one=[None,None]
    all_guaranteed=[None,None]
    counts=Counter()
    for dropped in range(world_count):
        used=(2*pin-1)^dropped
        score=Counter()
        active={}
        for j,(_,d,files) in enumerate(seq):
            if used&(1<<j):
                for i,file in enumerate(files):
                    score[file]+=unit//d
                    active[file]=(-j,i)
        ds=tuple(sorted(score,key=lambda f:(-score[f],active[f]))[:3])
        fs=tuple(sorted(score,key=lambda f:(-score[f],before[f]))[:3])
        counts["orders_changed"]+=ds!=fs
        counts["sets_changed"]+=set(ds)!=set(fs)
        counts["masks"]+=1
        if not dropped:
            assert ds==fs
            full_order=ds
        for j,z in enumerate([ds,fs]):
            if all_guaranteed[j] is None:
                one[j]=set(z)
                all_guaranteed[j]=set(z)
            all_guaranteed[j].intersection_update(z)
            if dropped.bit_count()<=1:
                one[j].intersection_update(z)
    counts["starting_files"]=len(full_order)
    for j,key in enumerate(["dynamic","static"]):
        counts[key+"_budget1_guarantees"]=len(one[j])
        counts[key+"_unlimited_guarantees"]=len(all_guaranteed[j])
    return counts


if __name__=="__main__":
    records=read(HERE/"windows.json.gz")
    summaries=read(HERE/"results.json")
    output={}
    for label,bank,roster,_ in sources():
        src=original(label)
        assert {k:canonical(v) for k,v in src.items()}==bank
        recurring={}
        for trace,seq in bank.items():
            occ=Counter(p for _,_,lst in seq for p in lst)
            if any(n>1 for n in occ.values()):
                recurring[trace]=dict(total_events=len(seq),recurring_files=sum(n>1 for n in occ.values()),
                                      latest_is_final_for_all=all(f in seq[-1][2] for f,c in occ.items() if c>1))
        panels={}
        for key in ["prefix","history_two_free"]:
            seen=set()
            keys=set()
            probes=Counter()
            for record in records[label][key]:
                s=record["trace"]
                left,right=record["left"],record["right"]
                seq=bank[s][left:right+1]
                assert record["task"]==roster[s][0]
                assert [z[0] for z in seq]==record["source_steps"]
                assert (s,left,right) not in seen
                seen.add((s,left,right))
                keys.add(roster[s][0])
                obs=independent(seq)
                assert all(record["counts"].get(x,0)==v for x,v in obs.items())
                probes.update(obs)
            expected={(s,a,b) for s,seq in bank.items() for b in range(len(seq)) for a in range(max(0,b-15),b+1)
                      if (a==max(0,b-15) if key=="prefix" else b-a>=2)}
            assert seen==expected and len(keys)==summaries[label][key]["distinct_tasks"]
            panels[key]=dict(windows=len(seen),keys=len(keys),masks=probes["masks"])
        output[label]=dict(reprojected_episodes=len(src),recurring_search_files=recurring,checks=panels)
    save(HERE/"audit.json",output,"--verify" in sys.argv)
    print(output)
