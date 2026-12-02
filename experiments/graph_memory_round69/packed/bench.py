"""Replay the same online address-set workload using three exact bitmap plans."""
import argparse
from collections import deque
import hashlib
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"suffix"))
from bench import generate
from index import DeadlineIndex
from bank import read,save


def as_list(mask):
    result=[]
    while mask:
        lo=mask & -mask
        result.append(lo.bit_length()-1)
        mask^=lo
    return result


class Scan:
    def __init__(self,h):
        self.index=DeadlineIndex(h,3)

    def add(self,event):
        self.index.add(event)

    def read(self,t,n,all_lengths):
        def mask(left):
            return sum(1<<p for p,d in self.index.deadlines.items() if d>=left)
        starts=range(t,t-n,-1) if all_lengths else (t-n+1,)
        return [mask(left) for left in starts]


class Buckets(Scan):
    def __init__(self,h):
        super().__init__(h)
        self.h=h
        self.ring=[0]*h

    def add(self,event):
        t=self.index.time+1
        left=t-self.h+1
        self.ring[t%self.h]=0
        old=[self.index.deadlines.get(p,-1) for p in event[1]]
        self.index.add(event)
        for p,previous in zip(event[1],old):
            current=self.index.deadlines.get(p,-1)
            if current<=previous or current<max(0,left):
                continue
            bit=1<<p
            if previous>=max(0,left):
                self.ring[previous%self.h]&=~bit
            self.ring[current%self.h]|=bit

    def read(self,t,n,all_lengths):
        answer=[]
        mask=0
        for l in range(t,t-n,-1):
            mask|=self.ring[l%self.h]
            if all_lengths:
                answer.append(mask)
        return answer if all_lengths else [mask]


class EachStart:
    """Independent incremental states, each using bit-parallel intersections and a cached answer."""
    def __init__(self,h):
        self.states=deque(maxlen=h)

    def add(self,event):
        flags=[1<<p for p in event[1]]
        current=sum(flags)
        self.states.append([0,{}])
        for state in self.states:
            reached,common=state
            preceding=0
            for flag in flags:
                if not flag & reached:
                    shared=common.get(flag,current) & current
                    if (preceding & shared).bit_count()<3:
                        reached|=flag
                        common.pop(flag,None)
                    else:
                        common[flag]=shared
                preceding|=flag
            state[0]=reached

    def read(self,t,n,all_lengths):
        return [s[0] for s in reversed(self.states)] if all_lengths else [self.states[0][0]]


PLANS={"scan":Scan,"buckets":Buckets,"each_start":EachStart}


def run(cls,streams,h,all_lengths,lists,check):
    write=read_ns=queries=cardinality=0
    digest=hashlib.sha256()
    for seq in streams:
        engine=cls(h)
        for t,event in enumerate(seq):
            a=perf_counter_ns()
            engine.add(event)
            b=perf_counter_ns()
            masks=engine.read(t,min(h,t+1),all_lengths)
            answers=[as_list(m) for m in masks] if lists else masks
            end=perf_counter_ns()
            write+=b-a
            read_ns+=end-b
            if check:
                if lists:
                    assert masks==[sum(1<<p for p in ps) for ps in answers]
                for m in masks:
                    digest.update(str(m).encode()+b"\n")
                    cardinality+=m.bit_count()
                queries+=len(masks)
    return (write,read_ns),(digest.hexdigest(),queries,cardinality)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    times=read(HERE/"times.json") if args.verify else {}
    summary={}
    for name,h,streams in generate():
        for batch in (False,True):
            for lists in (False,True):
                tag="/".join([name,"all" if batch else "one","lists" if lists else "bits"])
                ctr={m:run(cls,streams,h,batch,lists,True)[1] for m,cls in PLANS.items()}
                assert len(set(ctr.values()))==1
                if not args.verify:
                    times[tag]={m:[] for m in PLANS}
                    for cycle in range(6):
                        order=list(PLANS)
                        order=order[cycle%3:]+order[:cycle%3]
                        if cycle>=3:
                            order.reverse()
                        for m in order:
                            times[tag][m].append(run(PLANS[m],streams,h,batch,lists,False)[0])
                digest,queries,items=next(iter(ctr.values()))
                plans={}
                for m,pairs in times[tag].items():
                    assert len(pairs)==6
                    plans[m]={k:round(median(v)/1e6,4) for k,v in (
                        ("read_ms",[r for w,r in pairs]),("write_ms",[w for w,r in pairs]),
                        ("total_ms",[w+r for w,r in pairs]))}
                summary[tag]=dict(digest=digest,queries=queries,file_ids_returned=items,plans=plans)
        print(name,flush=True)
    save(HERE/"results.json",summary,args.verify)
    if not args.verify:
        save(HERE/"times.json",times,False)


if __name__=="__main__":
    main()
