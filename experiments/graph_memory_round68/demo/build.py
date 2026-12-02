"""Build the single offline HTML directly from authenticated event banks and the exact joint projection."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROUND=HERE.parent
SOURCE=ROUND/"event_retraction/claude"

def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)

def assemble():
    bank=read(SOURCE/"bank.json.gz");spare=read(SOURCE/"spare.json.gz")
    seal=read(SOURCE/"seal.json")
    for f in ("bank.json.gz","spare.json.gz","oracle.json.gz"):
        assert sha256((SOURCE/f).read_bytes()).hexdigest()==seal[f]["sha256"]
    records=read(ROUND/"archive/projection-records.json.gz")
    cases={}
    for col,name in enumerate(("fresh","retained")):
        rows={}
        exact=records["Claude-Code-"+name]
        for trace,stream in sorted(bank.items()):
            for row,extra in zip(stream,spare[trace],strict=True):
                t,source,n,h,imports,*windows=row
                assert t==extra[0]
                key=trace+"/"+str(t)
                r,cold,full,projection,lower,upper=exact[key]
                assert full==extra[1+col]+windows[col] and cold==len(extra[1+col]) and r==min(2,max(0,min(3,n)-h))
                assert lower==upper==sum(len(v) for _,v in projection)
                assert [e[1] for e in full]==[d for d,_ in projection]
                for (_,_,raw),(_,sub) in zip(full,projection,strict=True):
                    assert [p for p in raw if p in sub]==sub
                rows[key]=dict(source=source,n=n,h=h,width=r,imports=imports,cold=cold,events=full,compact=[v for _,v in projection])
        assert len(rows)==len(exact)==528
        cases[name]=rows
    assert set(cases["fresh"])==set(cases["retained"])
    obj=dict(cases=cases,presets=[
        dict(label="Hidden candidate",key="52233fa08a7cb32a/0/1",mode="fresh",drop=65,refill=False,cheap="winners"),
        dict(label="Restored search",key="da61adb7d1dcbd4d/0/0",mode="fresh",drop=42,refill=True,cheap="active_only"),
        dict(label="Shared evidence",key="6135c501abe22ebd/0/0",mode="fresh",drop=86,refill=False,cheap="winners")])
    for p in obj["presets"]:
        c=cases[p["mode"]][p["key"]]
        assert p["drop"] in [v[0] for v in c["events"][c["cold"]:]]
    payload=json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    tpl=(HERE/"page.tpl").read_text(encoding="utf-8-sig")
    for token in ("/* DATA */","/* RANKING */"):
        assert tpl.count(token)==1
    return tpl.replace("/* DATA */",payload).replace("/* RANKING */",(HERE/"ranking.js").read_text(encoding="utf8")).encode()

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    payload=assemble();file=HERE/"search-event-memory.html"
    if args.verify:
        assert file.read_bytes()==payload
    else:
        file.write_bytes(payload)
    print(len(payload),sha256(payload).hexdigest())
