"""Report update/query costs and verify all suffixes against independent maintained and rebuilt states."""
import argparse
from collections import Counter
import hashlib
import json
from platform import python_version
import random
from statistics import median
from time import perf_counter_ns

from index import DeadlineIndex, Rebuild, SuffixStates
from bank import HERE as INPUT,read,save
from reach import enumeration
from pathlib import Path
HERE=Path(__file__).resolve().parent
PLANS={"deadlines":DeadlineIndex,"suffixes":SuffixStates,"rebuild":Rebuild}


def work(streams,h,plan,mode,collect=False):
    totals=Counter()
    peak={}
    digest=hashlib.sha256()
    for seq in streams:
        engine=plan(h,3)
        for t,event in enumerate(seq):
            start=perf_counter_ns()
            engine.add(event)
            totals["write_ns"]+=perf_counter_ns()-start
            size=min(t+1,h)
            lengths=[size] if mode=="one" else range(1,size+1)
            start=perf_counter_ns()
            answers=[engine.get(n) for n in lengths]
            totals["read_ns"]+=perf_counter_ns()-start
            totals["queries"]+=len(answers)
            totals["updates"]+=1
            if collect:
                for v in answers:
                    digest.update(json.dumps(sorted(v),separators=(",",":")).encode()+b"\n")
                for k,v in engine.size().items():
                    peak[k]=max(peak.get(k,0),v)
    return dict(totals),peak,digest.hexdigest()


def generate():
    for corpus,file in (("swe","swe"),("mimo","mimo"),("new-mimo","new-mimo")):
        rows=read(INPUT/(file+".json.gz"))
        yield corpus,16,[tuple((d,tuple(ps)) for _,d,ps in es) for es in rows.values() if es]
    for pattern in ("uniform","topics"):
        rng=random.Random(69029)
        seq=[]
        for i in range(256):
            choices=range(50) if pattern=="uniform" else range(20*((i//8)%2),20*((i//8)%2)+30)
            ps=tuple(rng.sample(choices,12))
            seq.append((12,ps))
        for h in (8,16,32,64):
            yield pattern+"-"+str(h),h,[seq]


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    times=read(HERE/"times.json") if args.verify else {}
    summary={}
    for name,h,streams in generate():
        for mode in ("one","all"):
            tag=name+"/"+mode
            rows={}
            answers=set()
            for method,cls in PLANS.items():
                counts,peak,digest=work(streams,h,cls,mode,True)
                rows[method]=dict(peak=peak,updates=counts["updates"],queries=counts["queries"],output_sha256=digest)
                answers.add(digest)
            assert len(answers)==1
            if not args.verify:
                times[tag]={m:[] for m in PLANS}
                for round_ in range(6):
                    order=list(PLANS)
                    order=order[round_%3:]+order[:round_%3]
                    if round_>=3:
                        order.reverse()
                    for method in order:
                        counts,_,_=work(streams,h,PLANS[method],mode)
                        times[tag][method].append([counts["write_ns"],counts["read_ns"]])
            for method,s in rows.items():
                measurements=times[tag][method]
                assert len(measurements)==6
                s["write_ms"]=round(median(v[0] for v in measurements)/1e6,4)
                s["read_ms"]=round(median(v[1] for v in measurements)/1e6,4)
                s["total_ms"]=round(median(sum(v) for v in measurements)/1e6,4)
            summary[tag]=rows
            print(tag,{m:v["total_ms"] for m,v in rows.items()},flush=True)
    save(HERE/"results.json",summary,args.verify)
    if not args.verify:
        save(HERE/"times.json",times,False)


if __name__=="__main__":
    main()
