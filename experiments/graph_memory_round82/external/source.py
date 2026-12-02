"""Pinned retrieval benchmark. The input archive exposes no answer or relevance labels."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha1,sha256
import json
from pathlib import Path
from urllib.request import Request,urlopen

HERE=Path(__file__).resolve().parent
REV="da093fa47bc8d47e9f528a881c6a1b0485b842a8"
REPO="https://github.com/rohitg00/agentmemory"
BASE=f"https://raw.githubusercontent.com/rohitg00/agentmemory/{REV}/"
DATA="eval/data/coding-agent-life-v1/"
SOURCES=(DATA+"sessions.json",DATA+"queries.json","LICENSE","eval/runner/input.ts","eval/runner/load.ts",
         "eval/runner/cli.ts","eval/runner/coding-life.ts","eval/runner/score.ts","eval/runner/adapters/grep.ts",
         "eval/runner/adapters/bm25.ts","src/state/search-index.ts","src/state/search-layer.ts","src/state/stemmer.ts",
         "src/state/synonyms.ts","src/state/cjk-segmenter.ts")

def read(name):
    p=HERE/name
    raw=p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix==".gz" else raw)

def write(name,value,verify=False):
    p=HERE/name
    b=(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        assert read(name)==value,name
    else:
        with p.open("xb") as f:
            f.write(gzip.compress(b,mtime=0) if p.suffix==".gz" else b)

def retrieve(url,limit):
    req=Request(url,headers={"User-Agent":"R82 reproducibility"})
    with urlopen(req, timeout=30) as f:
        b=f.read(limit+1)
    assert len(b)<=limit,url
    return b

def hashes(raw):
    return dict(bytes=len(raw),sha256=sha256(raw).hexdigest(),
                git_blob=sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest())

def freeze(verify):
    tree=json.loads(retrieve(f"https://api.github.com/repos/rohitg00/agentmemory/git/trees/{REV}?recursive=1",3_000_000))
    blob={v["path"]:v for v in tree["tree"] if v["path"] in SOURCES}
    assert set(blob)==set(SOURCES) and not tree["truncated"]
    def get(path):
        data=retrieve(BASE+path,20000)
        meta=hashes(data)
        assert meta["git_blob"]==blob[path]["sha"] and meta["bytes"]==blob[path]["size"]
        if path==DATA+"queries.json":
            # Projection discards answer, type and goldSessionIds before any prediction.
            value=[{k:r[k] for k in ("id","question")} for r in json.loads(data)]
        elif path==DATA+"sessions.json":
            value=[{k:r[k] for k in ("id","timestamp","content")} for r in json.loads(data)]
        else:
            value=data.decode()
        return path,meta,value
    with ThreadPoolExecutor(max_workers=5) as pool:
        fetched=list(pool.map(get,SOURCES))
    write("sources.json",dict(repo=REPO,revision=REV,files={n:m for n,m,_ in fetched}),verify)
    content={n:v for n,_,v in fetched}
    write("inputs.json.gz",dict(questions=content.pop(DATA+"queries.json"),sessions=content.pop(DATA+"sessions.json")),verify)
    write("upstream.json.gz",content,verify)
    print("Pinned",len(fetched),"files; only question IDs and text exposed to prediction")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    freeze(cli.parse_args().verify)
