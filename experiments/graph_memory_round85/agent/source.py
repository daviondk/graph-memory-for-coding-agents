"""Blind, parent-only source navigation, snapshots and bounded edits."""
import ast
from collections import Counter
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
TASKS = json.loads((HERE / "tasks.json").read_bytes())
ARM = ("Latest", "History", "Direct")
ROOT = Path("D:/CodexResearch/x20-r56-solver")
REPOS = {"more-itertools":"more-itertools__more-itertools", "boltons":"mahmoud__boltons", "toolz":"pytoolz__toolz"}
FILES = {
    "more-itertools": ("more_itertools", "more recipes __init__"),
    "boltons": ("boltons", "iterutils dictutils listutils setutils timeutils funcutils typeutils mathutils queueutils statsutils namedutils tableutils strutils cacheutils"),
    "toolz": ("toolz", "itertoolz recipes dicttoolz functoolz compatibility __init__ utils"),
}
STOP = set("a an and as at be both by can caller calling do does for from gives has if in into is it no of on or should that the their there these this to when with without yields raises than can could make incorrect incorrectly".split())
def h(s):
    return sha256(s.encode() if isinstance(s,str) else s).hexdigest()

def store(name,obj,check=False):
    p=HERE/name
    if check:
        assert read(name)==obj, name
        return
    b=(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=None if name.endswith(".gz") else 2)+"\n").encode()
    p.write_bytes(gzip.compress(b,mtime=0) if name.endswith(".gz") else b)

def read(name):
    b=(HERE/name).read_bytes()
    return json.loads(gzip.decompress(b) if name.endswith(".gz") else b)

def git(task,*args):
    return subprocess.check_output(["git","--git-dir="+str(ROOT/REPOS[task["repo"]]),*args])

def words(s):
    items=re.findall(r"[a-zA-Z][a-zA-Z_0-9]*|[0-9]+",s)
    result=[]
    for item in items:
        low=item.lower()
        result.append(low)
        parts=re.sub(r"(?<=[a-z])(?=[A-Z])","_",item).lower().strip("_").split("_")
        if parts!=[low]:
            result.extend(p for p in parts if p)
    return [v for v in result if v not in STOP]

def source(task):
    p=task["parent"]
    package,names=FILES[task["repo"]]
    allowed={f"{package}/{n}.py" for n in names.split()}
    paths=sorted(allowed.intersection(git(task,"ls-tree","-r","--name-only",p,package).decode().splitlines()))
    raw={k:git(task,"show",p+":"+k).decode("utf-8-sig") for k in paths}
    files,defs={},{}
    for path,s in raw.items():
        try:
            tree=ast.parse(s)
        except SyntaxError:
            continue
        lines=s.splitlines()
        for elem in ast.walk(tree):
            body=getattr(elem,"body",[])
            if isinstance(body,list) and body and isinstance(body[0],ast.Expr) and isinstance(body[0].value,ast.Constant) and isinstance(body[0].value.value,str):
                node=body[0]
                for n in range(node.lineno,node.end_lineno+1):
                    lines[n-1]=None
        files[path]=lines
        def add(node,namespace):
            if isinstance(node,ast.ClassDef):
                for child in node.body:
                    add(child,namespace+node.name+".")
            elif isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                qual=namespace+node.name
                key=f"{path}:{qual}@{node.lineno}"
                ids=[i for i in range(node.lineno,node.end_lineno+1) if lines[i-1] is not None]
                defs[key]={"path":path,"qual":qual,"lines":ids}
        for node in tree.body:
            add(node,"")
    return raw,files,defs

def ranks(task,files,defs):
    counters={}
    for k,d in defs.items():
        text="\n".join(files[d["path"]][i-1] for i in d["lines"])
        counters[k]=Counter(words(text)+words(d["qual"])*8+words(d["path"])*2)
    return ranker(counters)

def ranker(counters):
    n=len(counters)
    df=Counter(t for bag in counters.values() for t in bag)
    lens={k:sum(b.values()) for k,b in counters.items()}
    avg=sum(lens.values())/n
    idf={t:math.log(1+(n-f+.5)/(f+.5)) for t,f in df.items()}
    def rank(query):
        qw=Counter(words(query))
        def score(k):
            bag=counters[k]
            norm=1.2*(.25+.75*lens[k]/avg)
            return sum(q*idf[t]*bag[t]*2.2/(bag[t]+norm) for t,q in qw.items() if bag[t])
        return sorted(counters,key=lambda k:(-score(k),k))
    return rank

def search(files,term):
    count={k:sum((s or "").casefold().count(term.casefold()) for s in lines) for k,lines in files.items()}
    return sorted((k for k in files if count[k]),key=lambda k:(-count[k],k))[:8]

def scene(task):
    raw,files,defs=source(task)
    rank=ranks(task,files,defs)
    order=rank(task["issue"])
    menu=list(dict.fromkeys(words(task["issue"])+[w for k in order[:16] for w in words(defs[k]["qual"])]))
    menu=[w for w in menu if len(w)>1 and w!="self"][:18]
    candidates=sorted(order[1:24],key=lambda k:h(task["id"]+"|85|"+k))
    return raw,files,defs,rank,order,menu,candidates

def selections(reply,menu):
    chosen=[]
    for c in re.findall("[A-R]",reply):
        i=ord(c)-65
        if i<len(menu) and menu[i] not in chosen:
            chosen.append(menu[i])
    return list(dict.fromkeys(chosen+menu))[:3]

def memories(task,files,defs,rank,order,terms):
    q=defs[order[0]]["path"]
    groups=[search(files,t) for t in terms]
    direct=[list(dict.fromkeys(defs[k]["path"] for k in rank(query)))[:8] for query in (
        task["issue"],task["issue"]+" "+terms[0]+" "+terms[1],task["issue"]+" "+terms[2])]
    return groups,{"Latest":groups[-1:] if q in groups[-1] else [], "History":[g for g in groups if q in g],"Direct":direct}

def translate(reply,slots,raw):
    try:
        edits=json.loads(reply)
        assert isinstance(edits,list) and len(edits)<=3
        out=[]
        for e in edits:
            branch,lo,hi,s=e
            assert branch in slots and type(lo)==type(hi)==int and hi>=lo and isinstance(s,str) and "\r" not in s
            path,visible=slots[branch]
            assert set(range(lo,hi+1))<=set(visible)
            assert all(p!=path or hi<a or lo>b for p,a,b,_ in out)
            out.append((path,lo,hi,s))
        if not out:
            return [],"empty"
        patched=apply(raw,out)
        for k,s in patched.items():
            ast.parse(s,filename=k)
        if all(s==raw[k] for k,s in patched.items()):
            return [],"unchanged"
        return [list(e) for e in out],"valid"
    except (ValueError,TypeError,KeyError,AssertionError,SyntaxError,RecursionError):
        return [],"invalid"

def apply(raw,edits):
    changed={}
    for path,lo,hi,s in sorted(edits,key=lambda e:(e[0],-e[1])):
        current=changed.get(path,raw[path]).splitlines(keepends=True)
        nl="\r\n" if current[lo-1].endswith("\r\n") else "\n"
        repl=s.replace("\n",nl).rstrip("\r\n")+nl if s else ""
        current[lo-1:hi]=[repl]
        changed[path]="".join(current)
    return changed

