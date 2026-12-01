"""Independent named-file, ordinal, label and opportunity audit for the first-read study."""
import argparse
import base64
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import posixpath
import subprocess
from fractions import Fraction
from statistics import mean
from urllib.parse import quote
from urllib.request import Request,urlopen
from concurrent.futures import ThreadPoolExecutor

HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round64"/"external"

def read(p):
    data=p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)

def write(p,x,verify):
    if verify: assert read(p)==x
    else:p.write_bytes((json.dumps(x,ensure_ascii=True,sort_keys=True,indent=2)+"\n").encode())

def lexical_check(observed,old):
    todo={q:o for q,o in observed.items() if o["status"]=="ok"}
    def fetch(item):
        q,x=item
        url="https://raw.githubusercontent.com/"+x["repo"]+"/"+x["base"]+"/"+quote(x["path"],safe="/")
        with urlopen(Request(url,headers={"Range":"bytes=0-4095","Accept-Encoding":"identity"}),timeout=15) as res:
            data=res.read(4096)
        assert len(data)==x["bytes"] and sha256(data).hexdigest()==x["sha256"]
        return q,base64.b64encode(data).decode()
    with ThreadPoolExecutor(max_workers=5) as pool:
        blobs=dict(pool.map(fetch,todo.items()))
    run=subprocess.run(["node","--expose-internals",str(HERE/"source_tokens.cjs")],input=json.dumps(blobs).encode(),capture_output=True,check=True)
    parsed=json.loads(run.stdout);mismatches={};stopped=0
    for q,r in parsed["results"].items():
        o=todo[q];tree=set(old[q]["tree"]);deps=[]
        for spec in r["specs"]:
            stem=posixpath.normpath(posixpath.join(posixpath.dirname(o["path"]),spec))
            suff=(".js",".json",".jsx",".ts",".tsx",".mjs",".cjs")
            options=[stem,*[stem+x for x in suff],*[posixpath.join(stem,"index"+x) for x in suff]]
            found=next((p for p in options if p in tree),None)
            if found and found!=o["path"] and found not in deps:deps.append(found)
            if len(deps)==8:break
        stopped+=r["stopped"]
        if deps!=o["imports"]:mismatches[q]=dict(acorn=deps,frozen=o["imports"])
    return dict(acorn=parsed["version"],responses=len(blobs),prefix_sha_agree=len(blobs),
                incomplete_tokens=stopped,identical_resolved_import_lists=len(blobs)-len(mismatches),mismatches=mismatches)

def run():
    ranks=read(HERE/"ranks.json.gz");obs=read(HERE/"observations.json.gz")
    grades=read(HERE/"per_query.json.gz");base=read(OLD/"article-source.json.gz")["rows"]
    labels=read(OLD/"article-labels.json.gz")["rows"]
    pp={};oracle={k:[] for k in ("native_import","native_union","direct_history","fixed_direct_history")}
    for q,r in ranks.items():
        native=r["native_paths"];obsr=obs[q]; direct=set(obsr["imports"]); gold=set(labels[q])
        root=native[0];tree=set(base[q]["tree"])
        hits=Counter();slots={}
        for anchor in obsr["imports"]:
            chosen=[(sha,paths) for sha,n,paths in base[q]["past"] if 2<=n<=20 and anchor in paths][:8]
            slots[anchor]=[sha for sha,paths in chosen]
            for _,paths in chosen:hits.update((set(paths)&tree)-direct-{root})
        assert slots==r["slots"] and hits==r["support"]
        orders={a:[native[i] for i in idx]+native[len(idx):] for a,idx in r["orders"].items()}
        assert len(orders)==9 and all(len(set(v))==len(v)==len(native) and set(v)==tree and v[0]==root for v in orders.values())
        for a in ("direct_history","direct","fixed_direct","fixed_direct_history"):
            k=min(20,len(native)) if a.startswith("fixed") else len(native)
            counts={p:hits[p] for p in native[1:k] if hits[p]}
            def score(i,p):
                history=(Fraction(1,9+sum(s>counts[p] for s in counts.values())) if p in counts and a.endswith("history") else 0)
                return Fraction(1,9+i)+Fraction(int(p in direct),9)+history
            independent=[native[0]]+[p for i,p in sorted(enumerate(native[1:k],1),key=lambda z:-score(*z))]+native[k:]
            assert orders[a]==independent
        for arm,seq in orders.items():
            pos=sorted(seq.index(p)+1 for p in gold)
            verify=grades[q]["grade"][arm]
            assert all(verify["Recall@"+str(k)]==sum(i<=k for i in pos)/len(gold) for k in (1,5,10,20))
            assert verify["MRR"]==1/pos[0] and verify["Hit@5"]==float(pos[0]<=5)
        for key,(starting,allowed) in {"native_import":(native,direct),"native_union":(native,direct|set(hits)),
            "direct_history":(orders["direct"],set(hits)),"fixed_direct_history":(orders["fixed_direct"],set(hits)&set(native[:20]))}.items():
            promotable=(gold&allowed)-{root}
            best=[root]+[p for p in starting[1:] if p in promotable]+[p for p in starting[1:] if p not in promotable]
            before=len(gold&set(starting[:5]));after=len(gold&set(best[:5]))
            assert after>=before
            if key in orders:assert after>=len(gold&set(orders[key][:5]))
            oracle[key].append((before/len(gold),after/len(gold),after>before))
        if grades[q]["grade"]["direct"]["Recall@5"]!=grades[q]["grade"]["direct_history"]["Recall@5"]:
            pp[q]={m:{p:orders[m].index(p)+1 for p in gold} for m in ("native","direct","direct_history")}
    return dict(queries=len(ranks),full_orders_checked=len(ranks)*4,labeled_metric_cells=len(ranks)*9*6,
                supported_peak_uses_hidden_labels={a:dict(start=mean(x[0] for x in vals),maximum=mean(x[1] for x in vals),
                improvable=sum(x[2] for x in vals)) for a,vals in oracle.items()},primary_changes=pp)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--online",action="store_true",help="Re-check pinned source hashes and compare Acorn tokenization")
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=run()
    write(HERE/"audit.json",facts,args.verify)
    if args.online:
        external=lexical_check(read(HERE/"observations.json.gz"),read(OLD/"article-source.json.gz")["rows"])
        write(HERE/"source-audit.json",external,args.verify)
        print(external)
    print(facts)
