"""Freeze the global-lookup route without inspecting the all-history answer."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
SHARED=HERE.parent
OLD=SHARED.parent/"history"
sys.path.insert(0,str(SHARED))
import forecast_shared as sh
from engine import require,write
from independent import decode_all
sys.path.insert(0,str(OLD))
from plans import Client

ARMS=("InternWrite","UniformParts","RawWrite","LatestRaw","Fixed4","Fused")


def compact(o):
    return json.dumps(o,sort_keys=True,separators=(",",":")).encode()


def get(name):
    p=HERE/name
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)


def put(name,value,verify):
    path=HERE/name
    raw=compact(value)+b"\n"
    data=gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw
    if verify:
        require(path.read_bytes()==data,name)
    else:
        with path.open("xb") as f:
            f.write(data)


def upstream():
    return dict(shared=sh.digest(SHARED/"seal.json"),history=sh.digest(OLD/"seal.json"),
                hist_forecasts=sh.digest(OLD/"forecasts.json.gz"),hist_code=sh.digest(OLD/"plans.py"),
                engine=sh.digest(SHARED/"engine.py"),decoder=sh.digest(SHARED/"independent.py"),
                data=sh.sources())


def sources():
    old=sh.snapshot.read(OLD/"forecasts.json.gz")
    for panel in sh.PANELS:
        for sid,task,project,rows in sh.snapshot.sessions(panel):
            seq=list(sh.projected(panel,sid,rows))
            t,p,digest,_=old[panel+"/"+sid]
            require((t,p,digest)==(task,project,sha256(compact(seq)).hexdigest()),"same complete-prefix input")
            yield panel,sid,task,project,seq


def freeze(verify):
    bank={}
    for panel,sid,task,project,seq in sources():
        images={m:b"" for m in ARMS}
        uniform=Client("UniformParts")
        trace=sha256()
        widths=[]
        out=[]
        for i,(words,reads) in enumerate(seq):
            success={}
            for m in ARMS:
                if m=="UniformParts":
                    uniform.write(words)
                    images[m]=b"".join(uniform.codes)
                    continue
                images[m],note=write(m,widths,images[m],words)
                success[m]=note=="accepted"
            widths.append(len(words))
            stored={m:decode_all(m,widths,b) for m,b in images.items() if m!="UniformParts"}
            sizes=[len(images[m]) for m in ARMS]
            require(max(sizes)<=26*(i+1),"26n")
            for m in ARMS:
                trace.update(len(images[m]).to_bytes(4,"big"))
                trace.update(images[m])
            calls=[]
            for step,q in reads:
                mask=0
                for j,m in enumerate(ARMS):
                    remote=uniform.route(q)[0] if m=="UniformParts" else any(r is None for r in stored[m])
                    mask|=int(remote)<<j
                calls.append([step,mask])
            out.append([sizes,calls])
        bank[panel+"/"+sid]=[task,project,out,trace.hexdigest()]
    put("forecasts.json.gz",bank,verify)
    put("seal.json",dict(files={f:sh.digest(HERE/f) for f in ("PROTOCOL_RU.md","freeze_history.py","forecasts.json.gz")},
                         upstream=upstream(),arms=ARMS),verify)
    print("sealed",len(bank),"panel-sessions")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    freeze(cli.parse_args().verify)
