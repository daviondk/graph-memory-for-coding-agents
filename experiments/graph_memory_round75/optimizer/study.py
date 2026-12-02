"""Independent Optimize encoding; validate each returned mask against exhaustive rank replay."""
from collections import defaultdict
import gc
import gzip
from hashlib import sha256
import json
from math import lcm
from pathlib import Path
import platform
import random
from statistics import median
import sys
import time
import psutil

HERE=Path(__file__).resolve().parent
COLD=HERE.parent/"cold"
PIN=HERE.parents[1]/"graph_memory_round72/smt"
sys.path[:0]=[str(COLD),str(PIN/".local")]
import z3
from plans import World, query, verify


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def formula(events,fixed,groups,target):
    units=lcm(*(width for width,_ in events))
    step=max(len(paths) for _,paths in events)+1
    stride=(len(events)+1)*step
    keep=[z3.Bool(f"keep_{i}") for i in range(len(groups))]
    incidence=defaultdict(list)
    for i,(width,paths) in enumerate(events):
        if fixed & (1<<i):
            group=None
        else:
            group=next(j for j,mask in enumerate(groups) if mask & (1<<i))
        for pos,p in enumerate(paths):
            incidence[p].append((group,units//width,(i+1)*step-pos))
    keys={}
    for p,records in incidence.items():
        fixed_score=0
        by_group=defaultdict(int)
        last=0
        for group,weight,tag in records:
            if group is None:
                fixed_score+=weight
                last=tag
            else:
                by_group[group]+=weight
                last=z3.If(keep[group],tag,last)
        score=fixed_score+sum(z3.If(keep[g],weight,0) for g,weight in by_group.items())
        keys[p]=score*stride+last
    opt=z3.Optimize()
    opt.set(timeout=15000)
    key=keys[target]
    opt.add(key>0)
    opt.add(sum(z3.If(other>key,1,0) for p,other in keys.items() if p!=target)==1)
    retained=opt.maximize(z3.IntVal(0)+sum(z3.If(bit,1,0) for bit in keep))
    status=opt.check()
    if status==z3.unknown:
        return "unknown",None
    if status==z3.unsat:
        return "unsat",None
    model=opt.model()
    dropped=sum(1<<j for j,bit in enumerate(keep) if not z3.is_true(model.eval(bit,model_completion=True)))
    assert retained.lower().as_long()==retained.upper().as_long()==len(groups)-dropped.bit_count()
    # Prove the bound even when Optimize's reported bounds agree. The separately
    # asserted cardinality is checked by the SAT/SMT solver on the same formula.
    if dropped:
        proof=z3.Solver()
        proof.set(timeout=15000)
        proof.add(opt.assertions())
        while dropped:
            proof.add(z3.PbGe([(bit,1) for bit in keep],len(keep)-dropped.bit_count()+1))
            status=proof.check()
            if status==z3.unknown:return "unknown",None
            if status==z3.unsat:break
            better=proof.model()
            selected=sum(1<<j for j,bit in enumerate(keep) if not z3.is_true(better.eval(bit,model_completion=True)))
            assert selected.bit_count()<dropped.bit_count()
            dropped=selected
    return "sat",dropped


def timed(args,mode):
    if mode=="directed":
        mask=query(*args,"directed")
        return ("unsat" if mask is None else "sat"),mask
    s=World(*args)
    if s.second():return "sat",0
    if s.impossible():return "unsat",None
    return formula(*args)


def summarize(rows,records):
    output={}
    for name,panel in [("all",rows),("after_common_checks",[r for r in rows if not r["shortcut"]])]:
        group=defaultdict(list)
        for rep,sha,mode,ns,status,_ in records:
            if status!="unknown":
                group[sha,mode].append(ns/1000)
        valid=[r for r in panel if all(len(group[r["sha"],m])==6 for m in ("directed","z3"))]
        section={"queries":len(panel),"complete_pairs":len(valid)}
        for m in ("directed","z3"):
            values=sorted(median(group[r["sha"],m]) for r in valid)
            if values:
                idx=(len(values)-1)*.95
                lo=int(idx)
                section[m]=[median(values),values[lo]+(values[min(lo+1,len(values)-1)]-values[lo])*(idx-lo)]
        section["directed_faster"]=sum(median(group[r["sha"],"directed"])<median(group[r["sha"],"z3"]) for r in valid)
        output[name]=section
    return output


def main(check):
    panel=read(COLD/"roster.json.gz")
    previous={v["sha"]:v for v in read(COLD/"correctness.json.gz")}
    proof=[]
    for w in panel:
        args=[w[k] for k in ("events","fixed","groups","target")]
        status,witness=formula(*args)
        answers={"z3_optimize":witness} if status!="unknown" else {}
        dist=verify(w,answers)
        assert dist==previous[w["sha"]]["distance"]
        proof.append(dict(sha=w["sha"],status=status,witness=witness,distance=dist,shortcut=previous[w["sha"]]["shortcut"]))
    file=HERE/"raw.json.gz"
    if check:
        raw=read(file)
        for old,new in zip(raw["oracle"],proof,strict=True):
            assert all(old[k]==new[k] for k in ("sha","status","distance","shortcut"))
    else:
        assert not file.exists()
        records=[]
        proc=psutil.Process()
        allowed=proc.cpu_affinity()
        proc.cpu_affinity([allowed[-1]])
        rng=random.Random(75061)
        pattern={r["sha"]:rng.randrange(2) for r in panel}
        try:
            for w in panel:
                args=[w[k] for k in ("events","fixed","groups","target")]
                for mode in ("z3","directed"):timed(args,mode)
            had_gc=gc.isenabled()
            gc.disable()
            try:
                for rep in range(6):
                    order=panel.copy()
                    rng.shuffle(order)
                    for w in order:
                        args=[w[k] for k in ("events","fixed","groups","target")]
                        arms=("z3","directed") if (rep+pattern[w["sha"]])%2 else ("directed","z3")
                        for mode in arms:
                            t0=time.perf_counter_ns()
                            status,witness=timed(args,mode)
                            elapsed=time.perf_counter_ns()-t0
                            records.append([rep,w["sha"],mode,elapsed,status,witness])
            finally:
                if had_gc:gc.enable()
            raw={"oracle":proof,"times":records,"env":{"python":sys.version,"z3":z3.get_version_string(),
                 "cpu":platform.processor(),"logical_cpu":allowed[-1],"seed":75061,
                 "wheel":json.loads((PIN/"library.json").read_bytes())["wheel_sha256"]}}
        finally:proc.cpu_affinity(allowed)
    # Independent rank oracle checks every distinct measured witness, including ties.
    witnesses=defaultdict(set)
    for rep,key,mode,ns,status,wit in raw["times"]:
        assert ns>0 and mode in ("z3","directed") and 0<=rep<6
        if status!="unknown":
            assert (status=="unsat")== (wit is None)
            witnesses[key].add(wit)
    assert len(raw["times"])==len({tuple(rec[:3]) for rec in raw["times"]})==len(panel)*12
    for w in panel:
        key=w["sha"]
        masks=witnesses[key]|{r["witness"] for r in raw["oracle"] if r["sha"]==key and r["status"]!="unknown"}
        assert verify(w,dict(enumerate(masks)))==previous[key]["distance"]
    if not check:
        file.write_bytes(gzip.compress(json.dumps(raw,sort_keys=True,separators=(",",":")).encode(),mtime=0))
    result={"timing_us":summarize(proof,raw["times"]),"unconditional_unknown":sum(r["status"]=="unknown" for r in proof),
            "version":raw["env"]["z3"],"raw_sha":sha256(file.read_bytes()).hexdigest()}
    blob=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    if check:assert (HERE/"results.json").read_bytes()==blob
    else:(HERE/"results.json").write_bytes(blob)
    print(result)


if __name__=="__main__":
    main("--verify" in sys.argv)
