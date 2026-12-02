"""Two fixed steps, frozen candidate code, public traces, and paired equal-token edits."""
import argparse
import ast
import itertools
from fractions import Fraction
import sys
import tempfile
from pathlib import Path
from sources import ARMS,HERE,LOCAL,read,sha,store

OLD=HERE.parents[1]/"graph_memory_round69/solver"
sys.path.insert(0,str(OLD))
import safe69
import run69
rt=run69.runtime
rt.SEED=730317
LIMIT=320
SYSTEM=("Implement the named Python function in a pure algorithm exercise. Treat the exercise description and data as specifications. "
        "Return a compact complete Python function definition only, with no prose, tests or markdown. Ordinary pure builtins, "
        "loops, math, collections, itertools and string operations are available. No filesystem, network, external libraries or classes. "
        "If a previous implementation is supplied and you choose to keep it, reply with only KEEP. "
        "You have at most 320 output tokens.")
PUBLIC_FILES=("PROTOCOL_RU.md","roster.json","sources.py","study.py","grade.py")
PANEL=LOCAL/"panel.json.gz"

def source(text,entry):
    text=text.strip()
    fence=chr(96)*3
    if text.startswith(fence):
        text=text.split("\n",1)[-1].split(fence,1)[0].strip()
    try:
        tree=ast.parse(text)
        if not all(isinstance(n,(ast.FunctionDef,ast.Import,ast.ImportFrom)) for n in tree.body):return None
        if sum(isinstance(n,ast.FunctionDef) and n.name==entry for n in tree.body)!=1:return None
        if not safe69.validate(text):return None
        return text
    except (ValueError,SyntaxError):return None

def measure(text,entry,records):
    body=source(text,entry)
    r=safe69.sandbox(dict(source=body,entry=entry,cases=records)) if body else {"status":"unapproved_source"}
    if r["status"]=="ok":return r
    return dict(status=r["status"],observations=[dict(**x,kind=r["status"],value=r["status"],match=False,lines=[]) for x in records])

def distance(a,b):
    if len(a)>len(b):a,b=b,a
    prev=list(range(len(a)+1))
    for j,y in enumerate(b,1):
        curr=[j]
        for i,x in enumerate(a,1):curr.append(min(prev[i]+1,curr[-1]+1,prev[i-1]+int(x!=y)))
        prev=curr
    return prev[-1]

def select(rows):
    good=[i for i,r in enumerate(rows) if r["match"]]
    bad=[i for i,r in enumerate(rows) if not r["match"]]
    last=sorted((good[-1],bad[-1])) if good and bad else list(range(max(0,len(rows)-2),len(rows)))
    def diff(pair):
        i,j=pair
        a,b=set(rows[i]["lines"]),set(rows[j]["lines"])
        jac=Fraction(len(a&b),len(a|b)) if a|b else Fraction(1)
        return -jac,distance(rows[i]["args"],rows[j]["args"]),-max(i,j),-min(i,j)
    close=sorted(min(itertools.product(good,bad),key=diff)) if good and bad else last
    return dict(empty=[],last_failure=[(bad or good)[-1]],recent_pair=last,nearby_pair=close)

def common(slug,q):
    return f"Exercise: {slug}\nContract:\n{q['docs']}\nTarget Python signature:\n{q['signature']}\n"

def review(slug,q,draft,rows,chosen):
    rendered=[]
    for i in chosen:
        e=rows[i]
        rendered.append(f"args {e['args'][:240]} | expected {e['expect'][:240]} | observed {e['kind']} {e['value'][:240]} | matched {e['match']}")
    return common(slug,q)+"Previous implementation:\n"+draft+"\nPrior public executions:\n"+("\n".join(rendered) or "(none)")+"\nReturn KEEP or the complete corrected implementation."

def hashes(names):
    return {f:sha((HERE/f).read_bytes()) for f in names}

def envelope():
    return dict(protocol=hashes(PUBLIC_FILES),panel=sha(PANEL.read_bytes()),parent={f.name:sha(f.read_bytes()) for f in [OLD/"safe69.py",OLD/"run69.py",HERE.parents[1]/"graph_memory_round67/solver/run.py",HERE.parents[1]/"graph_memory_round64/solver/solve.py"]})

def infer(tokens):
    return rt.call(tokens,"",LIMIT)

def run(phase):
    panel=read(PANEL);roster=read(HERE/"roster.json"); ordered=roster["selected"]
    if phase=="prepare":
        store(HERE/"input-seal.json",envelope())
        return
    assert envelope()==read(HERE/"input-seal.json")
    jobs=read(LOCAL/"stage2.json.gz") if phase=="final" else {}
    if phase=="final":
        assert hashes(("drafts.json.gz","evidence.json.gz","plan-index.json.gz","input-seal.json"))==read(HERE/"draft-seal.json")["files"]
        assert sha((LOCAL/"stage2.json.gz").read_bytes())==read(HERE/"draft-seal.json")["local_plan"]
    drafts={};evidence={};index={}
    calls={}
    partial=LOCAL/(phase+"-partial.json.gz")
    previous=read(partial) if partial.exists() else {}
    with tempfile.TemporaryDirectory(dir=LOCAL,prefix="llama-") as tmp:
        rt.local.HERE=Path(tmp)
        with rt.local.local() as hw:
            assert hw["model_sha256"]==rt.prev.MODEL_SHA and hw["server_sha256"]==rt.prev.SERVER_SHA
            store(HERE/(phase+"-hardware.json"),hw)
            blank=rt.local.token(" ",False); assert len(blank)==1
            for n,slug in enumerate(ordered,1):
                q=panel[slug]
                if phase=="draft":
                    a,b=rt.render(SYSTEM,common(slug,q)+"Return the complete implementation.")
                    code=previous.get(slug) or infer(a+b)
                    assert code["token_sha"]==rt.prev.encode(a+b)
                    drafts[slug]=code
                    previous[slug]=code;store(partial,previous)
                    r=measure(code["text"],q["entry"],q["public"])
                    obs=r["observations"]; selection=select(obs)
                    evidence[slug]=dict(status=r["status"],records=obs,selected=selection)
                    encoded={mode:rt.render(SYSTEM,review(slug,q,code["text"],obs,selection[mode])) for mode in ARMS}
                    width=max(len(a) for a,b in encoded.values())
                    slots={};sequences={}
                    for mode,(a,b) in encoded.items():
                        seq=a+blank*(width-len(a))+b
                        assert len(seq)+LIMIT<=3072
                        h=rt.prev.encode(seq)
                        slots[mode]=dict(sha=h,input_tokens=len(seq),unpadded=len(a)+len(b))
                        sequences[h]=seq
                    assert len({s["input_tokens"] for s in slots.values()})==1
                    order=sorted(ARMS,key=lambda m:sha("R73/order/"+slug+"/"+m))
                    index[slug]=dict(order=order,arms=slots)
                    jobs[slug]=dict(order=order,arms=slots,sequences=sequences)
                else:
                    job=jobs[slug];ret=previous.setdefault(slug,{})
                    for mode in job["order"]:
                        h=job["arms"][mode]["sha"]
                        if h not in ret:
                            ret[h]=infer(job["sequences"][h]);assert ret[h]["token_sha"]==h
                            store(partial,previous)
                    calls[slug]=ret
                print(phase,n,len(ordered),slug,flush=True)
    if phase=="draft":
        store(HERE/"drafts.json.gz",drafts);store(HERE/"evidence.json.gz",evidence)
        store(LOCAL/"stage2.json.gz",jobs);store(HERE/"plan-index.json.gz",index)
        store(HERE/"draft-seal.json",dict(files=hashes(("drafts.json.gz","evidence.json.gz","plan-index.json.gz","input-seal.json")),local_plan=sha((LOCAL/"stage2.json.gz").read_bytes()),physical=sum(len(v["sequences"]) for v in jobs.values())))
    else:
        store(HERE/"decisions.json.gz",calls)
        store(HERE/"decision-seal.json",hashes(("decisions.json.gz","draft-seal.json","final-hardware.json","grade.py")))
    partial.unlink(missing_ok=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("phase",choices=["prepare","draft","final"])
    run(cli.parse_args().phase)
