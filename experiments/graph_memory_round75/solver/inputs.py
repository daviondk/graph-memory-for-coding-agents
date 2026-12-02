"""Build the lexical and graph menus from clean sources and an already sealed read policy."""
import ast
from collections import Counter
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
DATA=Path("D:/CodexResearch")
TASKS={
    "pallets__click-1915":dict(src=DATA/"x20-r47-click-inputs/repository",pkg="src/click",
        issue=DATA/"x20-r47-click-inputs/problem.txt",base="329b1001755452c96dcefcf4a3c799a2463710e0"),
    "ipython__traitlets-670":dict(src=DATA/"x20-r38-traitlets-solver-export/repo",pkg="traitlets",
        issue=DATA/"x20-r38-traitlets-solver-export/problem_statement.txt",base="191ff75e93d56446b2c051f4dbb33e2f0e7be71d")}
ARMS=("bm25","mixed","history")
def h(b):
    return sha256(b if isinstance(b,bytes) else b.encode()).hexdigest()
def save(f,x):
    (HERE/f).write_bytes((json.dumps(x,ensure_ascii=True,sort_keys=True,indent=2)+"\n").encode())
def read(f):return json.loads((HERE/f).read_bytes())
def terms(s):
    out=[]
    for word in re.findall("[A-Za-z][A-Za-z0-9_]*",s.lower()):
        if len(word)<2:continue
        out.append(word)
        if "_" in word:out.extend(z for z in word.split("_") if len(z)>1)
    return out
def rank(corpus,q):
    bag={k:Counter(terms(doc)) for k,doc in corpus.items()}
    avg=sum(x.total() for x in bag.values())/len(bag);n=len(bag)
    tok=sorted(set(terms(q)))
    weight={t:math.log1p((n-sum(t in b for b in bag.values())+.5)/(sum(t in b for b in bag.values())+.5)) for t in tok}
    def score(key):
        b=bag[key];norm=1.2*(.25+.75*b.total()/max(1,avg))
        return sum(weight[t]*b[t]*2.2/(b[t]+norm) for t in tok if t in b)
    return sorted(corpus,key=lambda k:(-score(k),k))
def source_files(t):
    return {p.relative_to(t["src"]).as_posix():p for p in (t["src"]/t["pkg"]).rglob("*.py")
            if not ({"tests","testing","test","__pycache__"}&set(p.relative_to(t["src"]).parts)) and not p.name.startswith("test_") and p.name!="conftest.py"}
def get_methods(text,issue):
    tree=ast.parse(text);lines=text.splitlines()
    info={}
    def explore(body,prefix=""):
        for n in body:
            if isinstance(n,ast.ClassDef):
                explore(n.body,prefix+n.name+".")
            if not isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
            name=prefix+n.name
            st=n.lineno;end=n.end_lineno
            ds=set()
            if isinstance(n.body[0],ast.Expr) and isinstance(n.body[0].value,ast.Constant) and isinstance(n.body[0].value.value,str):
                ds.update(range(n.body[0].lineno,n.body[0].end_lineno+1))
            content="\n".join(lines[st-1:end])
            key=(name,st);info[key]=(st,end,ds,content)
    explore(tree.body)
    if not info:return []
    ordered=rank({k:(k[0]+" ")*3+data[-1] for k,data in info.items()},issue)[:70]
    return [dict(name=k[0],start=info[k][0],end=info[k][1],doc=sorted(info[k][2])) for k in ordered]
def get_inputs():
    pred_path=EXP/"graph_memory_round74/official/predictions.json.gz"
    pred={x["id"]:x for x in json.loads(gzip.decompress(pred_path.read_bytes()))["rows"]}
    output={}
    for iid,t in TASKS.items():
        issue=t["issue"].read_text("utf8");fs=source_files(t)
        raw={k:p.read_bytes() for k,p in fs.items()}
        lexical=rank({k:k+" "+b.decode("utf8") for k,b in raw.items()},issue)[:3]
        reverse={h(p)[:16]:p for p in fs}
        hist=[reverse[key] for key in pred[iid]["arms"]["mix_fifo"] if key in reverse]
        assert len(hist)==3
        mixed=[]
        for ls in (lexical,hist,lexical):
            mixed.append(next(x for x in ls if x not in mixed))
        menus={m:sorted(a,key=h) for m,a in zip(ARMS,(lexical,mixed,hist),strict=True)}
        subjects={}
        for p in set(sum(menus.values(),[])):
            methods=get_methods(raw[p].decode("utf8"),issue)
            subjects[p]=dict(methods=methods,hash=h(raw[p]))
        output[iid]=dict(base=t["base"],issue_sha=h(issue),file_hashes={p:h(b) for p,b in raw.items()},
                        menu=menus,lexical=lexical,history=hist,subjects=subjects)
    return dict(graph_predictions_sha=h(pred_path.read_bytes()),tasks=output)
if __name__=="__main__":
    if "--verify" in sys.argv:assert read("inputs.json")==get_inputs()
    else:save("inputs.json",get_inputs())
    for i,r in read("inputs.json")["tasks"].items():print(i,r["menu"])
