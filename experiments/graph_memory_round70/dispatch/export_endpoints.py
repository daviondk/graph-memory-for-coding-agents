"""Release all verified endpoint triples using a five-bit code and a per-window file dictionary."""
import argparse
import hashlib
import json
from bench import independent
from operators import HERE
from base import DATASETS,read,save,windows


def export():
    released={}
    for panel,source in DATASETS.items():
        packed=[]
        dig=hashlib.sha256()
        for wid,sid,left,events in windows(read(source)):
            source_orders=independent(events)
            files=[x[0] for x in source_orders[0]]
            values=[]
            for row in source_orders:
                codes=[lo-1+4*(hi-1)+16*absent for _,lo,hi,absent in row]
                decoded=[(p,1+(x&3),1+((x>>2)&3),bool(x&16)) for p,x in zip(files,codes,strict=True)]
                assert tuple(decoded)==row
                dig.update((json.dumps(decoded,separators=(",",":"))+"\n").encode())
                values.append(codes)
            packed.append(dict(window=wid,stream=sid,left=left,length=len(events),files=files,codes_by_mask=values))
        assert dig.hexdigest()==read(HERE/"verified.json")[panel]["answer_sha256"]
        released[panel]=packed
    return released


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true")
    args=cli.parse_args()
    data=export()
    if args.check:assert data==read(HERE/"endpoints.json.gz")
    else:save(HERE/"endpoints.json.gz",data)
