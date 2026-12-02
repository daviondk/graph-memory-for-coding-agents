"""Independent Fraction oracle, admissible equal-state counterexample, and real rolling prefixes."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from itertools import combinations,permutations,product
import argparse
import random
from memory import Event,choice
from replay import DATA,HERE,load,write,minimum
from stream import OnlineWindow

def literal(events,ids,width):
    weight={};priority={}
    for e in events:
        if e.id in ids:
            for pos,p in e.entries:
                key=(-e.id,pos)
                weight[p]=weight.get(p,Fraction())+Fraction(1,e.denominator)
                priority[p]=min(priority.get(p,key),key)
    return tuple(sorted(weight,key=lambda p:(-weight[p],priority[p]))[:width])

def masks_by_id(events):
    ids=[e.id for e in events]
    return (set(s) for n in range(len(ids)+1) for s in combinations(ids,n))

def independently_hot(events,width):
    W={p for active in masks_by_id(events) for p in literal(events,active,width)}
    return tuple(Event(e.id,e.denominator,tuple(item for item in e.entries if item[1] in W)) for e in events)

def multi(events,width,final=None):
    counters=Counter();buf=[];readers=[OnlineWindow(width),OnlineWindow(width,True)]
    for incoming in events:
        before=buf[-2:]
        expected_old=independently_hot(before,width)
        X={p for _,p in incoming.entries}
        W={p for e in expected_old for _,p in e.entries}
        old_lookup={e.id:dict((p,pos) for pos,p in e.entries) for e in before}
        gap={e.id for e,hot in zip(before,expected_old) if len(e.entries)!=len(hot.entries)}
        buf=(buf+[incoming])[-3:]
        truth=independently_hot(buf,width)
        for reader in readers:
            probes=reader.append(incoming)
            label="bounded" if reader.bounded_reads else "regular"
            candidate_ids=gap if reader.bounded_reads else set(old_lookup)
            want=(X-W) if candidate_ids and width else set()
            assert set(p for p,_ in probes)==want and len(probes)==len(want)
            for p,psts in probes:
                # Check the addresses, original ordinals and completeness of every cold posting.
                expected={(i,old_lookup[i][p]) for i in candidate_ids if p in old_lookup[i]}
                assert set(psts)==expected
            assert reader.hot==truth
            counters[label+"_postings"]+=sum(len(v) for _,v in probes)
            counters[label+"_probes"]+=len(probes)
            counters[label+"_misses"]+=sum(not v for _,v in probes)
            counters[label+"_missing_by_membership"]+=sum(len(old_lookup[e.id])-len(e.entries) for e in expected_old)
        for active in masks_by_id(buf):
            ref=literal(buf,active,width)
            assert all(choice(r.hot,active,width)==ref for r in readers)
            counters["subsets"]+=1
        counters["appends"]+=1
    counters["evictions"]=max(0,len(events)-3)
    if final is not None:
        for j,state in enumerate(final):
            deleted={e.id for k,e in enumerate(buf) if j&(1<<k)}
            active={e.id for e in buf}-deleted
            expected=tuple(state[0][0][:width])
            assert all(choice(r.hot,active,width)==expected for r in readers)
            counters["final_archived_prefixes"]+=1
    return counters

def adversary():
    traces=[[Event.from_list(17,2,[10,i]),Event.from_list(31,2,[30,20])] for i in (20,40)]
    before=[independently_hot(t[:-1],1) for t in traces]
    assert before[0]==before[1] and traces[0][-1]==traces[1][-1]
    assert minimum(traces[0][:-1],1)==minimum(traces[1][:-1],1)
    results=[literal(t,{17,31},1) for t in traces]
    blind=[choice(before[i]+(t[-1],),{17,31},1) for i,t in enumerate(traces)]
    assert results==[(20,),(30,)] and blind==[(30,),(30,)]
    for t in traces:
        multi(t,1)
    return dict(old_full_paths=[[10,20],[10,40]],old_hot_visible=[[0,10]],same_new_paths=[30,20],denominators=[2,2],
                full_top1=results,unverified_insertion_top1=blind,event_ids=[17,31])

def synthetic():
    # Exhaust every ordered list of up to two distinct names over a three-name universe.
    patterns=[(max(1,length),p) for length in range(3) for p in permutations((1,2,3),length)]
    stats=Counter();seen=0
    for seq in product(patterns,repeat=3):
        trace=[Event.from_list(5+11*j,d,p) for j,(d,p) in enumerate(seq)]
        for width in (0,1,2):
            stats.update(multi(trace,width));seen+=1
    rng=random.Random(680423);additional=Counter()
    for trial in range(600):
        length=rng.randint(4,10)
        seq=[]
        for i in range(length):
            paths=rng.sample(range(1,7),rng.randrange(5))
            seq.append(Event.from_list(100+i*3,rng.randint(max(1,len(paths)),10),paths))
        width=rng.randrange(3)
        additional.update(multi(seq,width))
    return dict(enumerated_sequences_with_width=seen,enumerated=dict(stats),random_sequences=600,random=dict(additional))

def real():
    result={}
    for name,folder in (("Claude",DATA/"claude"),("SWE",DATA)):
        inputs=("bank.json.gz","spare.json.gz","oracle.json.gz")
        seal=load(folder/"seal.json")
        assert all(sha256((folder/n).read_bytes()).hexdigest()==seal[n]["sha256"] for n in inputs)
        bank,spare,oracle=(load(folder/f) for f in inputs)
        for col,kind in enumerate(("fresh","retained")):
            total=Counter();unique=set()
            for trace,stream in sorted(bank.items()):
                for row,s,y in zip(stream,spare[trace],oracle[trace],strict=True):
                    old=s[col+1];hot=row[col+5]
                    full=old+hot
                    key=(trace,row[1],row[2],row[3],tuple(row[4]),tuple((i,d,tuple(p)) for i,d,p in full))
                    if key in unique:
                        continue
                    unique.add(key)
                    events=[Event.from_list(*e) for e in full]
                    assert [e.id for e in events]==sorted({e.id for e in events})
                    width=min(2,max(0,min(3,row[2])-row[3]))
                    total.update(multi(events,width,y[col+1]))
                    total["starting_sequences"]+=1
                    total["sequences_with_eviction"]+=len(events)>3
            result[name+"_"+kind]=dict(total)
    return result

def main(verify):
    report=dict(equal_view_counterexample=adversary(),synthetic=synthetic(),real=real())
    write(HERE/"audit.json",report,verify)
    print("Counterexample",report["equal_view_counterexample"],"Claude rolling",report["real"]["Claude_retained"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
