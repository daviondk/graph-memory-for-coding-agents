"""Pin public tasks and real bounded signature observations without any solver outcome."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

HERE=Path(__file__).resolve().parent
REPO=Path("D:/CodexResearch/x20-session3-quixbugs")
PIN="4257f44b0ff1181dedaedee6a447e133219fcebf"
MODES=("names","recent","linked")
SHORT=re.compile(rb"^def ([A-Za-z_]\w*)\(([^)\r\n]*)\):",re.M)

def h(x):
    return sha256(x if isinstance(x,bytes) else x.encode()).hexdigest()

def read(p):
    return json.loads(p.read_bytes())

def save(p,x):
    raw=(json.dumps(x,ensure_ascii=True,indent=2,sort_keys=True)+"\n").encode()
    if p.exists():
        assert json.loads(p.read_bytes())==json.loads(raw),p
    else:
        p.write_bytes(raw)

def content(rel):
    return subprocess.check_output(["git","-C",str(REPO),"show",PIN+":"+rel])

def names():
    raw=subprocess.check_output(["git","-C",str(REPO),"ls-tree","-r","--name-only",PIN,"python_programs"])
    return sorted(p for p in raw.decode().splitlines() if p.endswith(".py") and not p.endswith("_test.py") and p!="python_programs/node.py")

def issue(q):
    f=REPO/("json_testcases/"+q["id"]+".json")
    with f.open("rb") as stream:
        return [json.loads(stream.readline()) for _ in q["public"]]

def observe(path):
    with (REPO/path).open("rb") as fp:
        raw=fp.read(640)
    m=SHORT.search(raw)
    if m:
        tree=ast.parse("def f("+m[2].decode()+"):\n pass").body[0].args
        params=[arg.arg for arg in tree.args]
        signature="("+", ".join(params)+")"
        arity=len(params)
    else:
        signature="(header unavailable)"
        arity=None
    return dict(path=path,signature=signature,arity=arity,bytes=len(raw),prefix_sha256=h(raw))

def build():
    if subprocess.check_output(["git","-C",str(REPO),"rev-parse","HEAD"]).decode().strip()!=PIN:
        raise ValueError("Wrong pinned checkout")
    clean=subprocess.check_output(["git","-C",str(REPO),"status","--porcelain","--","python_programs","python_testcases","json_testcases","conftest.py"])
    assert not clean
    candidates=names()
    assert len(candidates)==40
    taskset=[]
    for f in sorted((REPO/"json_testcases").glob("*.json")):
        name=f.stem
        test=content(f"python_testcases/test_{name}.py")
        raw=content(f"json_testcases/{name}.json")
        lines=raw.splitlines()
        if len(lines)<5 or any(len(l)>550 for l in lines[:2]) or b"pytest.skip" in test:
            continue
        taskset.append(dict(id=name,public=[0,1],n=len(lines),fixtures_sha256=h(raw),test_sha256=h(test)))
    taskset.sort(key=lambda t:h("r67-live-file-v1/"+t["id"]))
    selected=taskset[:15]
    orbit=sorted(candidates,key=lambda p:h("r67-warmup-orbit-v1/"+p))
    for j,item in enumerate(selected):
        item["previous"]=[orbit[(j*8+i)%len(orbit)] for i in range(8)]
    return dict(source=PIN,candidates=candidates,eligible=[q["id"] for q in taskset],tasks=selected)

def emit():
    roster=build()
    save(HERE/"roster.json",roster)
    receipts={q["id"]:[observe(p) for p in q["previous"]] for q in roster["tasks"]}
    save(HERE/"observations.json",receipts)
    print("Fixed",len(roster["tasks"]),"of",len(roster["eligible"]),"algorithm tasks;",len(roster["candidates"]),"file names.")
if __name__=="__main__":
    emit()
