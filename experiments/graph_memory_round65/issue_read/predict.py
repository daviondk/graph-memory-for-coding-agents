"""Read at most the first 4 KiB of a pinned source path and seal file-address predictions."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from math import log
from fractions import Fraction
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

HERE=Path(__file__).resolve().parent
OLD=HERE.parents[1]/"graph_memory_round64"/"external"
sys.path.insert(0,str(OLD))
import rank_bugs as baseline

SUFFIXES=(".js",".json",".jsx",".ts",".tsx",".mjs",".cjs")
READABLE=set(SUFFIXES)-{".json"}
CAP=4096
EXCEPTIONS={"Pencilblue/4","Pencilblue/5"}
ARMS=("native","direct","direct_history","history","first_history","issue_history","placebo","fixed_direct","fixed_direct_history")
PROTOCOL="d653f62551576dd495a9f282b9604816bce89e99c4e3d71e66f1f62f987e369c"

def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)

def digest(b):
    return sha256(b).hexdigest()

def store(path,x,verify):
    if verify:
        assert read(path)==x,path
        return
    b=json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()
    path.write_bytes(gzip.compress(b,mtime=0) if path.suffix==".gz" else b+b"\n")

def sources():
    assert digest((HERE/"PROTOCOL_RU.md").read_bytes())==PROTOCOL
    inventory=read(OLD/"inventory.json.gz")["selected"]
    source=read(OLD/"article-source.json.gz")["rows"]
    prior=read(OLD/"article-actor-inputs.json.gz")
    ids=sorted(inventory.keys()-EXCEPTIONS)
    assert len(ids)==87 and set(inventory)==set(prior)==set(source)
    return {q:(inventory[q],source[q],prior[q]) for q in ids}

# Tokenize comments, string literals and templates as single tokens. No source is evaluated.
LEX=re.compile(r"""(?P<space>\s+)|(?P<comment>//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z))|(?P<str>'(?:\\[\s\S]|[^'\\\r\n])*'|"(?:\\[\s\S]|[^"\\\r\n])*")|(?P<template>\x60(?:\\[\s\S]|[^\x60\\])*(?:\x60|\Z))|(?P<ident>[$A-Za-z_][$\w]*)|(?P<other>.)""")

def specifiers(prefix):
    tokens=[(m.lastgroup,m.group()) for m in LEX.finditer(prefix.decode("utf8","replace"))
            if m.lastgroup not in ("space","comment")]
    words=[t for _,t in tokens]
    for i,(kind,word) in enumerate(tokens):
        if kind!="ident" or word not in ("import","export","require","from"):continue
        if i and words[i-1]==".":continue
        j=i+1
        if j>=len(tokens):continue
        if word in ("import","require") and words[j]=="(":
            j+=1
            if j+1>=len(tokens) or words[j+1]!=")":continue
        elif word=="from":
            # "from" must belong to import/export, up to the nearest statement delimiter.
            ok=False
            for k in range(i-1,-1,-1):
                if words[k]==";":break
                if tokens[k][0]=="ident" and words[k] in ("import","export"):ok=True;break
            if not ok:continue
        elif word!="import":continue
        if j<len(tokens) and tokens[j][0]=="str":
            name=words[j][1:-1]
            if name.startswith(("./","../")) and "\\" not in name:
                yield name

def edges(prefix,path,tree):
    found=[]
    for name in specifiers(prefix):
        base=posixpath.normpath(posixpath.join(posixpath.dirname(path),name))
        if base.startswith("../") or base.startswith("/"):continue
        opts=[base]+[base+s for s in SUFFIXES]+[posixpath.join(base,"index"+s) for s in SUFFIXES]
        target=next((x for x in opts if x in tree),None)
        if target and target!=path and target not in found:
            found.append(target)
            if len(found)==8:break
    return found

def obtain(item):
    q,(r,s,old)=item
    path,score=old["pool"][0]
    assert s["base"]==r["tag_bug"] and path in s["tree"]
    repo=r["url"].removeprefix("https://github.com/")
    assert re.fullmatch(r"BugsJS/[\w.-]+",repo) and re.fullmatch(r"[a-f0-9]{40}",s["base"])
    info=dict(base=s["base"],path=path,bytes=0,attempts=0,imports=[],repo=repo)
    if score<=0 or PurePosixPath(path).suffix.lower() not in READABLE:
        return q,dict(info,status="zero_bm25" if score<=0 else "extension")
    url=f'https://raw.githubusercontent.com/{repo}/{s["base"]}/{quote(path,safe="/")}'
    for i in range(3):
        try:
            info["attempts"]=i+1
            request=Request(url,headers={"Range":f"bytes=0-{CAP-1}","Accept-Encoding":"identity","User-Agent":"BugsJS-static-file-address-study"})
            with urlopen(request,timeout=12) as res:
                if res.status not in (200,206):raise ValueError(res.status)
                if res.status==206: assert res.headers["Content-Range"].startswith("bytes 0-")
                blob=res.read(CAP)
            return q,dict(info,status="ok",bytes=len(blob),sha256=digest(blob),imports=edges(blob,path,set(s["tree"])))
        except (HTTPError,URLError,TimeoutError) as err:
            kind=getattr(err,"code",None) or type(err).__name__
            if isinstance(kind,int) and kind in (400,401,403,404,410):break
            if i<2:time.sleep(i+1)
    return q,dict(info,status="unavailable",error=str(kind))

def full_bm25(query,files):
    docs=[baseline.path_terms(f) for f in files]
    avg=sum(sum(d.values()) for d in docs)/len(docs)
    df=Counter()
    for doc in docs:df.update(doc.keys())
    idf={w:log(1+(len(docs)-df[w]+.5)/(df[w]+.5)) for w in query if df[w]}
    scored=[]
    for f,doc in zip(files,docs):
        norm=1.2*(.25+.75*sum(doc.values())/avg) if avg else 1.2
        score=sum(idf[w]*doc[w]*2.2/(doc[w]+norm) for w in sorted(doc.keys() & idf.keys()))
        scored.append([f,score])
    return sorted(scored,key=lambda item:(-item[1],item[0]))

def neighborhood(anchors,events,files,first):
    unique=set(anchors)
    weights=Counter()
    selected={}
    for anchor in anchors:
        used=[]
        for sha,size,paths in events:
            if 2<=size<=20 and anchor in paths:
                used.append(sha)
                weights.update(p for p in paths if p in files and p not in unique and p!=first)
                if len(used)==8:break
        selected[anchor]=used
    return dict(weights),selected

def permutation(q,native,anchors,weights):
    groups=defaultdict(list)
    for p in native[1:]:
        if p not in anchors:groups[posixpath.dirname(p)].append(p)
    out={}
    for paths in groups.values():
        ps=sorted(paths,key=lambda p:(digest((q+"\0"+p).encode()),p))
        for p,other in zip(ps,ps[1:]+ps[:1]):
            if other in weights:out[p]=weights[other]
    assert sorted(out.values())==sorted(weights.values())
    return out

def rerank(native,anchors,weights,cut=None):
    mobile=native[1:cut]
    counts=Counter(weights[p] for p in mobile if p in weights)
    ranks={};higher=0
    for v,n in sorted(counts.items(),reverse=True):
        ranks[v]=1+higher;higher+=n
    score={}
    for i,p in enumerate(mobile,2):
        value=Fraction(1,8+i)
        if p in anchors:value+=Fraction(1,9)
        if p in weights:value+=Fraction(1,8+ranks[weights[p]])
        score[p]=value
    return native[:1]+sorted(mobile,key=lambda p:-score[p])+(native[cut:] if cut else [])

def predict(q,source,prefix):
    raw,s,old=source
    ranked=full_bm25(raw["terms"],s["tree"])
    assert ranked[:20]==old["pool"]
    order=[f for f,_ in ranked];tree=set(order);first=order[0]
    assert (prefix["path"],prefix["base"])==(first,s["base"])
    imports=prefix["imports"]
    literal=old["stored"]["explicit"]["anchors"]
    weights,episodes=neighborhood(imports,s["past"],tree,first)
    firstw,first_episodes=neighborhood([first] if ranked[0][1]>0 else [],s["past"],tree,first)
    literalw,literal_episodes=neighborhood(literal,s["past"],tree,first)
    shuffled=permutation(q,order,imports,weights)
    trials=dict(native=order,direct=rerank(order,imports,{}),direct_history=rerank(order,imports,weights),
                history=rerank(order,[],weights),placebo=rerank(order,imports,shuffled),
                first_history=rerank(order,[],firstw),issue_history=rerank(order,[],literalw),
                fixed_direct=rerank(order,imports,{},20),fixed_direct_history=rerank(order,imports,weights,20))
    assert set(trials)==set(ARMS)
    idx={p:i for i,p in enumerate(order)}
    # Compact positive changes and encode full rankings as permutations of native file IDs.
    compact={}
    for name,seq in trials.items():
        assert seq[0]==first and len(seq)==len(tree) and set(seq)==tree
        compact[name]=[idx[p] for p in seq[:max((i+1 for i,(p,b) in enumerate(zip(seq,order)) if p!=b),default=0)]]
    return dict(repo=raw["project"],base=s["base"],native_paths=order,orders=compact,
                imports=imports,support=weights,placebo=shuffled,slots=episodes,first_slots=first_episodes,
                literal_slots=literal_episodes,first_support=len(firstw),literal_support=len(literalw))

def expand(row,arm):
    prefix=row["orders"][arm]
    return [row["native_paths"][i] for i in prefix]+row["native_paths"][len(prefix):]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--collect",action="store_true",help="Fetch the capped prefixes by exact public revision")
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    inputs=sources()
    file=HERE/"observations.json.gz"
    if args.collect:
        with ThreadPoolExecutor(max_workers=5) as pool:
            observations=dict(pool.map(obtain,inputs.items()))
        store(file,observations,args.verify)
    observations=read(file)
    assert inputs.keys()==observations.keys()
    out={q:predict(q,r,observations[q]) for q,r in inputs.items()}
    ranked=HERE/"ranks.json.gz"
    store(ranked,out,args.verify)
    paths=[HERE/"predict.py",HERE/"PROTOCOL_RU.md",file,ranked,OLD/"inventory.json.gz",OLD/"article-source.json.gz",OLD/"article-actor-inputs.json.gz",OLD/"rank_bugs.py",OLD/"collect.py"]
    receipt=dict(n=len(inputs),digest={p.relative_to(HERE.parents[1]).as_posix():digest(p.read_bytes()) for p in paths})
    store(HERE/"seal.json",receipt,args.verify)
    print("sealed",len(out),dict(Counter(r["status"] for r in observations.values())))

if __name__=="__main__":
    main()
