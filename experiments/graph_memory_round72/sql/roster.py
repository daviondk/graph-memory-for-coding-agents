from collections import defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
CODEC=HERE.parent/"order_codec"

def h(s):return sha256(s.encode() if isinstance(s,str) else s).hexdigest()

def write(name,obj):
    data=(json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(",",":"))+"\n").encode()
    (HERE/name).write_bytes(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)

def read(name,root=HERE):
    buf=(root/name).read_bytes()
    return json.loads(gzip.decompress(buf) if name.endswith(".gz") else buf)

def make():
    groups=defaultdict(list)
    for x in read("frames.json.gz",CODEC):
        if x["scope"]!="session":continue
        n=x["stop"]; key=x["run"]+"/"+x["session"]
        mask=(int(h("R72/sql/mask/"+key),16)% (1<<n)) | (1<<(n-1))
        band=next(u for u in (3,6,10,16) if n<=u)
        groups[x["run"],band].append(dict(key=key,n=n,mask=mask,band=band,run=x["run"]))
    panel=[r for k,items in sorted(groups.items()) for r in sorted(items,key=lambda r:h("R72/sql/panel/"+r["key"]))[:2]]
    return dict(records=sum(map(len,groups.values())),panel=panel,sources={n:h((CODEC/n).read_bytes()) for n in ("study.py","encode.py","frames.json.gz","records.bin.gz")})

if __name__=="__main__":
    result=make();write("roster.json",result);print(len(result["panel"]),[(x["n"],x["run"]) for x in result["panel"]])
