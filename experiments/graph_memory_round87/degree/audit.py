"""Audit published group images using independent bitwise parsing and exact rational scores."""
from collections import Counter
from fractions import Fraction
import gzip
from io import BytesIO
import json
from pathlib import Path
from measure import cases


HERE=Path(__file__).resolve().parent


def unpack(image,n,limit):
    stream=BytesIO(image)
    pos={}
    for m in range(n,0,-1):
        header=stream.read(1)
        assert len(header)==1
        ng=header[0]
        raw_ids=stream.read(ng*2)
        assert len(raw_ids)==ng*2
        ids=[int.from_bytes(raw_ids[j:j+2],"big") for j in range(0,len(raw_ids),2)]
        length=(ng*m*5+7)//8
        coded=stream.read(length)
        assert len(coded)==length
        bits=[(b>>i)&1 for b in coded for i in range(8)]
        assert all(x==0 for x in bits[ng*m*5:])
        for j,f in enumerate(ids):
            offsets=range(5*m*j,5*m*(j+1),5)
            assert f not in pos
            pos[f]=[sum(bits[v+b]*(1<<b) for b in range(5)) for v in offsets]
            assert pos[f]==sorted(pos[f]) and all(1<=r<=20 for r in pos[f])
        if len(pos)>=limit:
            break
    return pos,stream.tell()


def main():
    if not __debug__:
        raise ValueError("use a regular Python interpreter")
    data=json.loads(gzip.decompress((HERE/"items.json.gz").read_bytes()))
    summary=json.loads((HERE/"results.json").read_bytes())["panels"]
    sums={}
    for panel,q,project,lists,ref,cf,rounds,digest in cases():
        gold={}
        for listing in lists:
            for i,f in enumerate(listing,1):
                gold.setdefault(f,[]).append(i)
        gold={f:sorted(v) for f,v in gold.items()}
        image=bytes.fromhex(data[panel][q]["image_hex"])
        entire,used=unpack(image,len(lists),len(gold)+1)
        assert entire==gold and used==len(image)
        part,wire=unpack(image,len(lists),5)
        score={f:sum(Fraction(1,60+p) for p in v) for f,v in part.items()}
        assert sorted(score,key=lambda f:(-score[f],f))[:5]==ref
        assert wire==data[panel][q]["wire"]["bytes"] and len(part)==data[panel][q]["wire"]["files"]
        totals=sums.setdefault(panel,Counter())
        totals.update(bytes=wire,index_bytes=used,countfloor_wire=cf,queries=1)
    for panel,s in sums.items():
        assert s["queries"]==summary[panel]["queries"]
        assert s["bytes"]==summary[panel]["wire"]["bytes"]
        assert all(s[k]==summary[panel]["totals"][k] for k in ("index_bytes","countfloor_wire"))
    print("Independently decoded all",sum(v["queries"] for v in sums.values()),"full groups and serving prefixes")


if __name__=="__main__":
    main()
