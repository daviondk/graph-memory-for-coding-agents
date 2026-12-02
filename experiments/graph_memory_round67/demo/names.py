"""Recover names for observed paths outside base trees, checking the complete frozen visit projection."""
import argparse
import gzip
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE=Path(__file__).resolve().parent
UNSEEN=HERE.parent/"unseen"
sys.path.insert(0,str(UNSEEN))
from freeze import CACHE, digest, packed, read, retrieve


def recover():
    obs=read(UNSEEN/"observed.json.gz")
    receipts=read(UNSEEN/"receipts.json.gz")
    roster=read(UNSEEN/"cohort.json")["tasks"]
    needed=[k for k,events in obs.items() if any(p>=receipts[k]["catalog_size"] for _,_,p in events)]
    args=[(q,a,roster[q]) for q,a in (k.split("/") for k in sorted(needed))]
    output={}
    with ThreadPoolExecutor(8) as pool:
        for q,a,events,receipt in pool.map(retrieve,args):
            k=q+"/"+a
            assert receipts[k]["sha256"]==receipt["sha256"]
            names=read(CACHE/(roster[q]["base"]+".paths.gz"))
            ids={p:i for i,p in enumerate(names)}
            last=None
            seen=[]
            for step,event in enumerate(events):
                if len(event)==3 and event[1]!=last:
                    last=event[1]
                    seen.append([step,event[0],ids.setdefault(last,len(ids))])
            assert seen==obs[k]
            output[k]={str(i):p for p,i in ids.items() if i>=len(names)}
    return output


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    data=packed(recover())
    file=HERE/"extra_paths.json.gz"
    if args.verify:
        assert data==file.read_bytes()
    else:
        file.write_bytes(data)
    print("Non-catalog path receipt",len(data),digest(data))
