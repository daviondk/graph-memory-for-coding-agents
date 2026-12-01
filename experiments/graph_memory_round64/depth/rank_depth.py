"""Apply a fixed two-band reorder to archived top-20 rankings with exact anchor reservations."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
R63=HERE.parents[1]/"graph_memory_round63"
PROTOCOL="c326a7f2b024e5e36ca6bf9bcd567616e4c413e469d626ab58fc9b98b423c237"
SOURCES={
    "codenib":(("codenib/inputs.json.gz","bb359c448344e0521e2d5f57e358ec27c154a412353b16f9af38633d58dfd3c9"),
               ("codenib/ranks.json.gz","b19a58b0144e51dac5d21d8daff7464dea3de2f610490b077950a37447d56516")),
    "qwen8":(("dense_transfer/inputs.json.gz","b0554ae4923ac8863d7b4ab7acd1910bf418dea329a5dbb73409d549ccc4a405"),
             ("path_control/ranks.json.gz","2234927c7627fd1b495d8e6a9bc8b4fe38c9d8910aed4a60daff24f1eb8692c8")),
}
VARIANTS={"guard":("history","path_history"),"guard_native":("native","path_history"),
          "history_native_order":("history","native"),"native_history_order":("native","history")}
CONTROLS=("native","history","path_history")


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def write(path,value):
    compact=path.suffix==".gz"
    raw=(json.dumps(value,sort_keys=True,indent=None if compact else 2,separators=(",",":") if compact else None)+"\n").encode()
    path.write_bytes(gzip.compress(raw,mtime=0) if compact else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def source(panel):
    result=[]
    for name,pin in SOURCES[panel]:
        f=R63/name
        assert digest(f)==pin
        result.append(read(f))
    return result


def frozen_indices(task):
    anchors=set(task["anchors"])
    return {i for i,path in enumerate(task["paths"]) if path in anchors}


def combine(selector,preference,frozen):
    result=list(selector)
    for begin in (0,10):
        slots=[i for i in range(begin,begin+10) if i not in frozen]
        candidates={selector[i] for i in slots}
        ranking=[candidate for candidate in preference if candidate in candidates]
        for i,c in zip(slots,ranking,strict=True):
            result[i]=c
    assert sorted(result)==list(range(20))
    assert set(result[:10])==set(selector[:10]) and all(result[i]==i for i in frozen)
    return result


def predict(panel):
    tasks,old=source(panel)
    assert tasks.keys()==old.keys()
    forecasts={}
    for q,r in tasks.items():
        fixed=frozen_indices(r)
        saved={m:old[q][m] for m in CONTROLS}
        assert all(order[i]==i for order in saved.values() for i in fixed)
        for m,(s,f) in VARIANTS.items():
            saved[m]=combine(saved[s],saved[f],fixed)
        forecasts[q]=saved
    return forecasts


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    assert digest(HERE/"PROTOCOL_RU.md")==PROTOCOL
    results={p:predict(p) for p in SOURCES}
    path=HERE/"ranks.json.gz"
    if args.verify:
        assert results==read(path)
    else:
        write(path,results)
    seal=dict(ranks=digest(path),protocol=PROTOCOL,actor=digest(HERE/"rank_depth.py"),n={p:len(v) for p,v in results.items()},
              inputs={p:dict(v) for p,v in SOURCES.items()})
    if args.verify:
        assert read(HERE/"seal.json")==seal
    else:
        write(HERE/"seal.json",seal)
    print(seal["ranks"],seal["n"])
