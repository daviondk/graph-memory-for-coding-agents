"""Reconstruct every query through R59/R60 prepare and verify answers/wire sizes."""
from bisect import bisect_left
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"resume"))
from run_resume import BEST, PANELS, digest, prepare, varints


def read_price(f, prefix, previous, current):
    if f<0:
        return [0,0,-1]
    if previous is None:
        body=len(BEST(current))
        return [2+len(varints([f]))+body,body,-1]
    fence=previous[-1]+1 if previous else 0
    additions=tuple(v-fence for v in current if v>=fence)
    assert previous+tuple(a+fence for a in additions)==current
    body=len(BEST(additions)) if additions else 0
    return [2+len(varints([f,fence]))+body,body,len(previous)]


def main():
    dataset=json.loads(gzip.decompress((HERE/"runs.json.gz").read_bytes()))["cases"]
    out=Counter()
    for panel,p in PANELS.items():
        streams=json.loads(gzip.decompress(p.read_bytes()))
        for name,stream in streams.items():
            events=[]
            schedule=[]
            for op in prepare(stream,"B")[0]:
                if op[0]=="w":
                    assert len(events)==op[1]
                    events.append(set(op[3]))
                else:
                    schedule.append((len(events),op[1]))
            positions=[q[0] for q in schedule]
            for w in dataset[panel+"/"+name]:
                cut=w["cut"]
                resume=bisect_left(positions,cut+16)
                assert resume==w["resume_index"]
                assert [(r[0],r[1]) for r in w["reads"]]==schedule[resume:]
                mru=[]
                for prefix,f in schedule[:bisect_left(positions,cut)]:
                    if f<0:
                        continue
                    if f in mru:
                        mru.remove(f)
                    mru.insert(0,f)
                    mru=mru[:8]
                assert mru==w["retained_mru"]
                cache={}
                for cap,amounts in w["prices"].items():
                    saved=mru[:int(cap)]
                    cache[cap]={f:tuple(j for j in range(cut) if f in events[j]) for f in saved}
                    snapshot=len(varints([cut,len(saved)])) if int(cap) else 0
                    for f,known in cache[cap].items():
                        blob=BEST(known)
                        snapshot+=len(varints([f,len(blob)]))+len(blob)
                    assert amounts==[snapshot,snapshot]
                for t,f,num,checksum,arms in w["reads"]:
                    ids=tuple(j for j in range(t) if f in events[j])
                    assert checksum==digest(varints(ids)) and num==len(ids)
                    for cap,observed in arms.items():
                        assert observed==read_price(f,t,cache[cap].get(f),ids)
                        if f>=0:
                            cache[cap][f]=ids
                        out["exact_arm_reads"]+=1
                    out["replayed_reads"]+=1
                out["windows"]+=1
    print(json.dumps(dict(out),indent=2))


if __name__=="__main__":
    main()
