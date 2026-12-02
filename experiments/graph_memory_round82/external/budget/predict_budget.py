"""Spend one fixed BM25 anchor plus one selected read before a two-document model decision."""
import argparse
import gzip
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import time
from urllib.error import URLError

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from predict import EXP, h, key as parent_key, native, neighbors
from source import read as parent_read

ARMS=("BM25","Link","Shuffled")
SYSTEM=("Answer the question using the two archived session records below. Choose A or B, whichever most directly "
        "supports the answer. If and only if the question asks which PR, return that PR number if given by the records. "
        "After the letter write a vertical bar, then the PR number including # or a minus sign if no number applies. "
        "Return no other text.")
GRAMMAR='root ::= [AB] "|" ("-" | "#" [0-9] [0-9]? [0-9]? [0-9]?)'
PINS=("PROTOCOL_RU.md","predict_budget.py","hardware.json","calls.json.gz","predictions.json.gz",
      "../source.py","../inputs.json.gz","../upstream.json.gz","../sources.json","../predict.py","../native.mjs")


def read(name):
    p=HERE/name
    raw=p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix==".gz" else raw)

def save(name,value,check=False):
    p=HERE/name
    if check:
        assert read(name)==value,name
        return
    raw=(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    with p.open("xb") as f:
        f.write(gzip.compress(raw,mtime=0) if p.suffix==".gz" else raw)

def key(*fields):
    return h("|".join(map(str,(820422,*fields))))

def material(x):
    orig=native(x)
    graph=neighbors(x["sessions"])
    order=sorted(graph,key=lambda s:parent_key("graph-cycle",s))
    switch={s:order[(i+1)%len(order)] for i,s in enumerate(order)}
    perm={switch[s]:[switch[t] for t in adj] for s,adj in graph.items()}
    docs={s["id"]:s for s in x["sessions"]}
    trials={}
    for q in x["questions"]:
        uid=q["id"]
        bm=orig[uid]["BM25"]
        assert len(bm)==5 and len(set(bm))==5
        pos={s:i for i,s in enumerate(bm)}
        slates={"BM25":bm[:2]}
        for name,g in (("Link",graph),("Shuffled",perm)):
            candidates=g[bm[0]]
            second=min(candidates,key=lambda s:pos.get(s,5)) if candidates else bm[1]
            assert second!=bm[0]
            slates[name]=[bm[0],second]
        for orient in (0,1):
            for name in sorted(ARMS,key=lambda m:key(uid,orient,m)):
                pair=slates[name]
                sort=sorted(pair,key=lambda d:key(uid,d),reverse=bool(orient))
                lines=[f'{letter} [Source session date: {docs[s]["timestamp"]}]\n{docs[s]["content"]}'
                       for letter,s in zip("AB",sort)]
                message="Question: "+q["question"]+"\n\n"+"\n\n".join(lines)
                trials[f"{uid}/{orient}/{name}"]=dict(message=message,shown=sort,slate=pair)
    return trials

def predictions(trials,calls):
    assert trials.keys()==calls.keys() and len(calls)==90
    rows={}
    for k,t in trials.items():
        q,orient,name=k.split("/")
        r=calls[k]
        assert h(t["message"])==r["message_sha"]
        match=re.fullmatch(r"([AB])\|(-|#\d{1,4})",r["text"].strip())
        chosen=t["shown"]["AB".index(match[1])] if match else None
        pr=int(match[2][1:]) if match and match[2]!="-" else None
        row=rows.setdefault(q,{}).setdefault(name,dict(slate=t["slate"],choices=[],pr=[]))
        assert row["slate"]==t["slate"] and len(row["choices"])==int(orient)
        row["choices"].append(chosen)
        row["pr"].append(pr)
    return rows

def collect(trials):
    assert not (HERE/"seal.json").exists()
    sys.path.insert(0,str(EXP/"graph_memory_round64/solver"))
    import solve as local
    journal=HERE/".progress.jsonl"
    records=[json.loads(line) for line in journal.read_bytes().splitlines()] if journal.exists() else []
    calls=dict(records)
    assert len(records)==len(calls)
    with tempfile.TemporaryDirectory() as temp:
        local.HERE=Path(temp)
        with local.local() as hw:
            marker="R82_TWO_SESSION_CONTEXT_e301"
            frame=local.post("/apply-template",dict(messages=[{"role":"system","content":SYSTEM},{"role":"user","content":marker}],
                       chat_template_kwargs={"enable_thinking":False}))["prompt"]
            head,tail=frame.split(marker)
            pre,after,space=local.token(head,True),local.token(tail,True),local.token(" ")
            assert len(space)==1
            bodies={k:local.token(v["message"]) for k,v in trials.items()}
            maximum=max(map(len,bodies.values()))+len(pre)+len(after)
            budget=512 if maximum<=512 else 768
            assert maximum<=budget
            if not (HERE/"hardware.json").exists():
                save("hardware.json",dict(**hw,python=sys.version,temperature=0,seed=820422,grammar=GRAMMAR,
                                          input_budget=budget,template_sha=h(frame),limit=16,cache_prompt=False))
            for k,body in bodies.items():
                used=len(body)+len(pre)+len(after)
                tokens=pre+space*(budget-used)+body+after
                digest=h(struct.pack(f"<{len(tokens)}I",*tokens))
                if k in calls:
                    assert calls[k]["token_sha"]==digest
                    continue
                errors=[]
                row=dict(message_sha=h(trials[k]["message"]),token_sha=digest,meaningful_tokens=used,request_tokens=budget,
                         text="",output_tokens=0,model_input=None,errors=errors)
                before=time.perf_counter()
                for _ in range(3):
                    try:
                        res=local.post("/completion",dict(prompt=tokens,temperature=0,top_k=1,n_predict=16,seed=820422,
                            cache_prompt=False,stream=False,grammar=GRAMMAR),timeout=90)
                        assert res["tokens_evaluated"]==budget and res["timings"]["cache_n"]==0
                        row.update(text=res["content"],output_tokens=res["tokens_predicted"],model_input=res["tokens_evaluated"])
                        break
                    except (TimeoutError,URLError) as exc:
                        errors.append(type(exc).__name__)
                row["seconds"]=round(time.perf_counter()-before,6)
                with journal.open("ab") as f:
                    f.write((json.dumps([k,row],sort_keys=True)+"\n").encode())
                    f.flush()
                calls[k]=row
                if len(calls)%15==0:
                    print("Completed",len(calls),flush=True)
    save("calls.json.gz",calls,(HERE/"calls.json.gz").exists())
    save("predictions.json.gz",predictions(trials,calls),(HERE/"predictions.json.gz").exists())
    save("seal.json",{n:h((HERE/n).read_bytes()) for n in PINS})
    journal.unlink(missing_ok=True)

def verify():
    seal=read("seal.json")
    assert set(seal)==set(PINS)
    for name,pin in seal.items():
        assert h((HERE/name).read_bytes())==pin,name
    trials=material(parent_read("inputs.json.gz"))
    actual=predictions(trials,read("calls.json.gz"))
    assert actual==read("predictions.json.gz")
    print("90 individual model outputs and all two-record selections verified")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    if cli.parse_args().verify:
        verify()
    else:
        collect(material(parent_read("inputs.json.gz")))
