"""One-way export of official development labels for the CodeNib 4B training pool."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)

def write(p,obj):
    data=(json.dumps(obj,sort_keys=True,indent=None if p.suffix==".gz" else 2,
                     separators=(",",":") if p.suffix==".gz" else None)+"\n").encode()
    p.write_bytes(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)

def dev(q):
    return sha256(q.encode()).digest()[0]%2==0

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");args=cli.parse_args()
    dispatch=EXP/"graph_memory_round64/dispatch"
    inputs=read(dispatch/"base4-inputs.json.gz")
    # The release bundles all cases. Only the precomputed dev keys are dereferenced and exported.
    raw=read(dispatch/"base4-truth.json.gz")
    official=read(EXP/"graph_memory_round63/codenib/labels.json.gz")["observations"]
    assert all(("dev" if dev(q) else "heldout")==official[q]["split"] for q in inputs)
    ids=sorted(q for q in inputs if dev(q))
    rows={q:sorted({p-1 for p in raw[q]["original_ranks"] if 1<=p<=20}) for q in ids}
    assert len(rows)==164 and len(inputs)-len(rows)==181
    p=HERE/"training-labels.json.gz"
    if args.verify:
        assert rows==read(p)
    else:
        write(p,rows)
    print("Dev labels exported",len(rows),sha256(p.read_bytes()).hexdigest())
