"""Seal routes, after-action image lengths and image digests before SQL grading."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

from engine import ARMS,after,local,require,write

HERE=Path(__file__).resolve().parent
CODEC=HERE.parent/"codec"
sys.path.insert(0,str(CODEC))
import snapshot

PANELS=("Cursor3","Cursor4","Claude3","Claude4")
STATUS=("unchanged","accepted","rejected","deferred")


def load(name):
    p=HERE/name
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)


def put(name,value,verify):
    p=HERE/name
    raw=(json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode()
    data=gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw
    if verify:
        require(p.read_bytes()==data,name)
    else:
        with p.open("xb") as f:
            f.write(data)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def sources():
    seal=snapshot.read(CODEC/"seal.json")
    require(all(digest(snapshot.EXP/f)==h for f,h in seal["sources"].items()),"upstream sealed source")
    require(digest(CODEC/"snapshot.py")==seal["files"]["snapshot.py"],"upstream chronology")
    return {"r84_codec_seal":digest(CODEC/"seal.json"),"r84_snapshot":digest(CODEC/"snapshot.py"),
            "r84_actions_seal":digest(snapshot.ACTIONS/"seal.json")}


def projected(panel,sid,rows):
    # This map checks collisions only for the data auditor; no client policy sees it.
    seen={}
    def key(x):
        y=int(sha256(f"r84/key/{sid}/{x}".encode()).hexdigest()[:13],16) if panel.startswith("Cursor") else x
        require(seen.setdefault(y,x)==x and 0<=y<1<<52,"52-bit projection")
        return y
    for row in rows:
        yield tuple(key(x) for x in row.words),[(seq,key(x)) for seq,x in row.queries]


def image_step(trace,code,blob,n,arm):
    require(arm=="FullRawUnlimited" or len(blob)<=26*n,"state capacity")
    trace.update(struct.pack("<BI",code,len(blob)))
    trace.update(blob)


def predict_arm(arm,source):
    trace=sha256()
    widths=[]
    image=b""
    out=[]
    for i,(words,calls) in enumerate(source):
        image,note=write(arm,widths,image,words)
        widths.append(len(words))
        image_step(trace,0,image,len(widths),arm)
        result=[len(image),STATUS.index(note),[]]
        for seq,q in calls:
            is_local,r=local(arm,widths,image,i,q)
            # A miss in the client routes first; only then give a first-hit policy
            # the full answer an exact archive would return for this request.
            if is_local:
                status="unchanged"
            else:
                image,status=after(arm,widths,i,image,words if q in words else ())
            image_step(trace,1,image,len(widths),arm)
            result[-1].append([seq,int(is_local),len(image),STATUS.index(status)])
        out.append(result)
    return [out,trace.hexdigest()]


def freeze(verify):
    pins=sources()
    bank={}
    for panel in PANELS:
        for sid,task,project,rows in snapshot.sessions(panel):
            source=list(projected(panel,sid,rows))
            bank[panel+"/"+sid]=[task,project,{arm:predict_arm(arm,source) for arm in ARMS}]
    put("forecasts.json.gz",bank,verify)
    files=("PROTOCOL_RU.md","engine.py","forecast_shared.py","forecasts.json.gz")
    put("seal.json",dict(files={f:digest(HERE/f) for f in files},sources=pins,arms=ARMS,status=STATUS),verify)
    print("sealed routes for",len(bank),"panel-sessions")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    freeze(cli.parse_args().verify)
