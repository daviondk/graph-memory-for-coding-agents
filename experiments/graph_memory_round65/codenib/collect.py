"""Read at most the initial 4 KiB of a single immutable anchor. Never execute source text."""
import concurrent.futures
import gzip
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
DISPATCH=EXP/"graph_memory_round64/dispatch"
CACHE=Path("D:/CodexResearch/x20-r65-codenib-content")
LIMIT=4096
EXTENSIONS={".py",".go",".rs",".java",".ts",".tsx",".js",".jsx",".mjs",".cjs"}


def read(path):
    raw=Path(path).read_bytes()
    return json.loads(gzip.decompress(raw) if Path(path).suffix==".gz" else raw)


def write(name,obj):
    data=(json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    (HERE/name).write_bytes(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)


def digest(x):
    return hashlib.sha256(x).hexdigest()


def source_key(row):
    if not row["anchors"]:
        return None
    p=row["anchors"][0]
    return row["repo"],row["base"],p


def ident(key):
    return digest("\0".join(key).encode())


def acquire(key):
    repo,base,path=key
    rid=ident(key); ext=PurePosixPath(path).suffix.lower()
    assert re.fullmatch(r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+",repo) and re.fullmatch(r"[a-f0-9]{40}",base)
    assert path and not path.startswith("/") and ".." not in PurePosixPath(path).parts
    url=f"https://raw.githubusercontent.com/{repo}/{base}/"+urllib.parse.quote(path,safe="/")
    meta=dict(repo=repo,base=base,path=path,url=url,extension=ext,bytes=0)
    if ext not in EXTENSIONS:
        return rid,dict(meta,status="unsupported")
    f=CACHE/(rid+".bin")
    etagfile=CACHE/(rid+".http.json")
    if f.exists() and etagfile.exists():
        blob=f.read_bytes();http=json.loads(etagfile.read_bytes())
        assert len(blob)<=LIMIT and digest(blob)==http["sha256"]
    else:
        hdr={"User-Agent":"immutable-repository-research/1","Range":f"bytes=0-{LIMIT-1}","Accept-Encoding":"identity"}
        for attempt in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url,headers=hdr),timeout=16) as res:
                    cr=res.headers.get("Content-Range")
                    if res.status not in (200,206) or (res.status==206 and (not cr or not cr.startswith("bytes 0-"))):
                        raise ValueError("invalid_range")
                    blob=res.read(LIMIT)
                    http=dict(status=res.status,etag=res.headers.get("ETag"),content_range=cr,sha256=digest(blob))
                f.write_bytes(blob);etagfile.write_text(json.dumps(http),encoding="utf8")
                break
            except (OSError,ValueError) as error:
                if isinstance(error,urllib.error.HTTPError) and error.code in (403,404,429):
                    return rid,dict(meta,status=f"http_{error.code}")
                if attempt==2:
                    return rid,dict(meta,status="error_"+type(error).__name__)
                time.sleep(.5*(attempt+1))
    status="ok"
    try:
        # A partial final UTF-8 character or line is outside the visible complete-line prefix.
        view=blob.rsplit(b"\n",1)[0] if len(blob)==LIMIT and not blob.endswith(b"\n") and b"\n" in blob else blob
        if b"\0" in view:
            status="binary"
        else:
            view.decode("utf8")
    except UnicodeDecodeError:
        status="not_utf8"
    return rid,dict(meta,bytes=len(blob),sha256=http["sha256"],http_status=http["status"],etag=http["etag"],content_range=http["content_range"],status=status)


def main():
    CACHE.mkdir(parents=True,exist_ok=True)
    inputs=read(DISPATCH/"base4-inputs.json.gz")
    second=read(DISPATCH/"base06-inputs.json.gz")
    assert len(inputs)==345 and inputs.keys()==second.keys()
    keymap={q:source_key(r) for q,r in inputs.items()}
    assert keymap=={q:source_key(r) for q,r in second.items()}
    distinct=sorted(set(k for k in keymap.values() if k))
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        receipts=dict(pool.map(acquire,distinct))
    write("sources.json.gz",dict(queries={q:ident(k) if k else None for q,k in keymap.items()},receipts=receipts))
    print("Unique anchor keys",len(distinct),"available",sum(r["status"]=="ok" for r in receipts.values()),"cached file bytes",sum(r["bytes"] for r in receipts.values()))

if __name__=="__main__":
    main()
