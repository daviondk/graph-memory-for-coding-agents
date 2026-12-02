"""Pin public Exercism modules, project author test ASTs, and keep held-out cases outside inference."""
import argparse
import ast
import concurrent.futures
import gzip
import hashlib
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
LOCAL = HERE / ".local"
REV = "479f11b44b02337b0413e805b948491c2179615a"
SLUGS = """acronym all-your-base anagram armstrong-numbers binary-search bob book-store change diamond
dominoes etl flatten-array isogram knapsack largest-series-product luhn matching-brackets pangram
pascals-triangle perfect-numbers pig-latin prime-factors raindrops rectangles roman-numerals saddle-points
say scrabble-score series spiral-matrix sublist transpose word-count wordy""".split()
ARMS = ("empty", "last_failure", "recent_pair", "nearby_pair")

def sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()

def store(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if path.suffix==".gz":
        data=gzip.compress(data,mtime=0)
    path.write_bytes(data)

def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)

def get(slug, asset):
    f = LOCAL / "upstream" / slug / asset
    if not f.exists():
        url=f"https://raw.githubusercontent.com/exercism/python/{REV}/exercises/practice/{slug}/{asset}"
        for n in range(3):
            try:
                with urlopen(Request(url, headers={"User-Agent":"Exercism-static-study"}),timeout=15) as result:
                    b=result.read(400000)
                    if len(b)>=400000: raise ValueError("unexpected file size")
                    f.parent.mkdir(parents=True,exist_ok=True)
                    f.write_bytes(b)
                    break
            except HTTPError as e:
                if e.code==404 or n==2:raise
                time.sleep(1)
            except (TimeoutError,URLError):
                if n==2:raise
                time.sleep(1)
    return f.read_bytes()

def parse_tests(source, names):
    groups={key:[] for key in names}
    methods=0
    for cls in ast.parse(source).body:
        if not isinstance(cls,ast.ClassDef):continue
        for method in cls.body:
            if not isinstance(method,ast.FunctionDef) or not method.name.startswith("test_"):continue
            methods+=1
            if len(method.body)!=1 or method.decorator_list:continue
            expr=method.body[0]
            if not isinstance(expr,ast.Expr) or not isinstance(expr.value,ast.Call):continue
            statement=expr.value
            if not isinstance(statement.func,ast.Attribute) or not isinstance(statement.func.value,ast.Name) or statement.func.value.id!="self" or statement.keywords:continue
            pred=statement.func.attr
            args=statement.args
            if pred=="assertEqual" and len(args)==2:
                calls=[i for i,a in enumerate(args) if isinstance(a,ast.Call) and isinstance(a.func,ast.Name) and a.func.id in groups]
                if len(calls)!=1:continue
                call=args[calls[0]]
                try:expected=ast.literal_eval(args[1-calls[0]])
                except (ValueError,SyntaxError):continue
            elif pred in ("assertTrue","assertFalse") and len(args)==1:
                call=args[0]; expected=pred=="assertTrue"
            else:continue
            if not (isinstance(call,ast.Call) and isinstance(call.func,ast.Name) and call.func.id in groups and not call.keywords):continue
            try:inputs=tuple(ast.literal_eval(a) for a in call.args)
            except (ValueError,SyntaxError):continue
            groups[call.func.id].append(dict(name=method.name,args=repr(inputs),expect=repr(expected),
                truth=pred in ("assertTrue","assertFalse"),line=method.lineno,source=ast.unparse(statement)))
    return groups,methods

def one(slug):
    try:
        # Resolve filenames from track metadata rather than giving function names to the evaluator.
        cfg=json.loads(get(slug,".meta/config.json"))["files"]
        implementation=cfg["solution"][0]; tests=cfg["test"][0]
        stub=get(slug,implementation);raw=get(slug,tests);docs=get(slug,".docs/instructions.md")
    except (HTTPError,KeyError,IndexError) as e:
        return slug,dict(status="missing_track_asset",error=str(e)),None,None
    names={f.name:f for f in ast.parse(stub).body if isinstance(f,ast.FunctionDef)}
    groups,total=parse_tests(raw,names)
    entry=min(groups,key=lambda name:(-len(groups[name]),name)) if groups else None
    ids=groups.get(entry,[])
    info=dict(entry=entry,methods=total,eligible=len(ids),implementation=implementation,test_module=tests,
              hashes={implementation:sha(stub),tests:sha(raw),".docs/instructions.md":sha(docs)})
    if len(ids)<6:return slug,dict(status="insufficient_direct_methods",**info),None,None
    assert len({x["name"] for x in ids})==len(ids)
    cut=min(10,len(ids)//2)
    order=sorted(ids,key=lambda x:sha("R73/split/"+slug+"/"+x["name"]))
    public={row["name"] for row in order[:cut]}
    revealed=[{k:v for k,v in x.items() if k!="source"} for x in ids if x["name"] in public]
    held=[x["name"] for x in ids if x["name"] not in public]
    signature=ast.unparse(names[entry]).splitlines()[0]
    panel=dict(signature=signature,docs=docs.decode("utf8").strip()[:2600],entry=entry,
               implementation=implementation,public=revealed)
    return slug,dict(status="eligible",public=[x["name"] for x in revealed],heldout=held,**info),panel,groups[entry]

def roster():
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(one,SLUGS))
    by={s:i for s,i,_,_ in results}
    selected=sorted((s for s,i,_,_ in results if i["status"]=="eligible"), key=lambda s:sha("R73/task/"+s))[:24]
    panel={s:v for s,_,v,_ in results if s in selected}
    public=dict(revision=REV,candidates=by,selected=selected,public_case_digest={s:sha(json.dumps(v["public"],sort_keys=True)) for s,v in panel.items()})
    store(HERE/"roster.json",public);store(LOCAL/"panel.json.gz",panel)
    print("Selected",len(selected),"eligible",sum(i["status"]=="eligible" for i in by.values()),"public",sum(len(by[s]["public"]) for s in selected),"heldout",sum(len(by[s]["heldout"]) for s in selected))
    for k,i in by.items():
        print(k,i["status"],i.get("eligible"),i.get("methods"),i.get("entry"))

if __name__=="__main__":
    roster()
