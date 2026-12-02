"""Rank sessions with pinned native lexical adapters and equal-budget local Qwen completions."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from math import log
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from source import HERE,read,write

EXP=HERE.parents[1]
ARMS=("Link","Raw","Shuffled")
LETTERS="ABCDEFGHIJKLMNO"
SYSTEM=("Act as a maintainer retrieving prior session evidence for a question. Read the dated records, "
        "then rank the five different sessions that best substantiate the answer. Put direct evidence first, "
        "and include complementary evidence for multi-part questions. A neighbor index, if supplied, suggests "
        "related records; confirm from their actual text. Reply only with five different capital letters, separated by commas.")
GRAMMAR='root ::= [A-O] "," [A-O] "," [A-O] "," [A-O] "," [A-O]'
CORE=("PROTOCOL_RU.md","sources.json","inputs.json.gz","upstream.json.gz","source.py","predict.py","native.mjs",
      "hardware.json","calls.json.gz","predictions.json.gz")

def h(b):
    return sha256(b if isinstance(b,bytes) else b.encode()).hexdigest()

def key(*parts):
    return h("|".join(map(str,(820411,*parts))))

def neighbors(sessions):
    bag={}
    freq=Counter()
    for s in sessions:
        body=s["content"].lower()
        words=set(re.findall(r"[a-z0-9_]{3,}",body))
        refs=set(re.findall(r"#\d+|`[^`\n]+`",body))
        bag[s["id"]]=words|refs
        freq.update(words|refs)
    weights={w:(3 if w[0] in "#`" else 1)*log((len(sessions)+1)/(n+1))**2 for w,n in freq.items() if n<=5}
    out={}
    for uid,terms in bag.items():
        scores={v:sum(weights.get(w,0) for w in sorted(terms&other)) for v,other in bag.items() if v!=uid}
        out[uid]=[v for v in sorted(scores,key=lambda v:(-scores[v],v)) if scores[v]>0][:2]
    return out

def design(x):
    docs={s["id"]:s for s in x["sessions"]}
    graph=neighbors(x["sessions"])
    cycle=sorted(docs,key=lambda d:key("graph-cycle",d))
    for q in x["questions"]:
        for repeat in range(3):
            ids=sorted(docs,key=lambda d:key(q["id"],repeat,d))
            names=dict(zip(ids,LETTERS))
            renamed={v:cycle[(j+1+repeat)%len(cycle)] for j,v in enumerate(cycle)}
            rewired={renamed[v]:[renamed[p] for p in adj] for v,adj in graph.items()}
            for arm in sorted(ARMS,key=lambda m:key(q["id"],repeat,m)):
                table="(none)" if arm=="Raw" else "\n".join(
                    names[v]+" "+" ".join(names[w] for w in (graph if arm=="Link" else rewired)[v]) for v in ids)
                texts=[f'{names[d]} [Source session date: {docs[d]["timestamp"]}]\n{docs[d]["content"]}' for d in ids]
                message="Question: "+q["question"]+"\n\nSessions:\n"+"\n\n".join(texts)+"\n\nNeighbor index:\n"+table
                yield f'{q["id"]}/{repeat}/{arm}',ids,message

def native(x,labels=None,ranks=None):
    request=dict(inputs=x,modules=read("upstream.json.gz"),labels=labels,ranks=ranks)
    with tempfile.TemporaryDirectory() as work:
        r=subprocess.run(["node","--disable-warning=ExperimentalWarning",str(HERE/"native.mjs"),work],
            input=json.dumps(request).encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if r.returncode:
            raise RuntimeError(r.stderr.decode(errors="replace")[-2000:])
        return json.loads(r.stdout)

def decode(text,ids):
    letters=re.findall("[A-O]",text)
    repaired=list(dict.fromkeys(letters))
    repaired.extend(c for c in LETTERS if c not in repaired)
    return [ids[LETTERS.index(c)] for c in repaired[:5]],len(set(letters))!=5 or len(letters)!=5

def assemble(x,calls):
    base=native(x)
    output={i:{a:[s] for a,s in arms.items()} for i,arms in base.items()}
    seen=set()
    for name,ids,message in design(x):
        i,repeat,arm=name.split("/")
        rec=calls[name]
        assert h(message)==rec["message_sha"] and rec["request_tokens"] in (2304,3072)
        seq,repaired=decode(rec["text"],ids)
        record=output[i].setdefault(arm,[])
        assert len(record)==int(repeat)
        record.append(seq)
        seen.add(name)
    assert seen==set(calls) and len(seen)==135
    return output

def generate(x):
    assert not (HERE/"seal.json").exists(),"predictions sealed"
    sys.path.insert(0,str(EXP/"graph_memory_round64/solver"))
    import solve as local
    journal=HERE/".progress.jsonl"
    old=[json.loads(line) for line in journal.read_bytes().splitlines()] if journal.exists() else []
    calls={k:v for k,v in old}
    assert len(calls)==len(old)
    with tempfile.TemporaryDirectory() as temp:
        local.HERE=Path(temp)
        with local.local() as hw:
            sample="R82_QWEN_EVIDENCE_e3028a43"
            frame=local.post("/apply-template",dict(messages=[{"role":"system","content":SYSTEM},{"role":"user","content":sample}],
                       chat_template_kwargs={"enable_thinking":False}))["prompt"]
            head,tail=frame.split(sample)
            pre,after,space=local.token(head,True),local.token(tail,True),local.token(" ")
            assert len(space)==1
            prompts={k:(h(message),local.token(message)) for k,ids,message in design(x)}
            budget=2304 if max(len(v)+len(pre)+len(after) for _,v in prompts.values())<=2304 else 3072
            assert max(len(v)+len(pre)+len(after) for _,v in prompts.values())<=budget
            assert budget+16<=int(hw["server_args"][hw["server_args"].index("--ctx-size")+1]),"context size insufficient"
            if not (HERE/"hardware.json").exists():
                write("hardware.json",dict(**hw,python=sys.version,node=subprocess.check_output(["node","--version"],text=True).strip(),
                      temperature=0,seed=820411,max_output=16,grammar=GRAMMAR,template_sha=h(frame),input_budget=budget,cache_prompt=False))
            for k,(message_sha,body) in prompts.items():
                tokens=pre+space*(budget-len(pre)-len(after)-len(body))+body+after
                token_sha=h(struct.pack(f"<{len(tokens)}I",*tokens))
                if k in calls:
                    assert calls[k]["token_sha"]==token_sha and calls[k]["message_sha"]==message_sha
                    continue
                params=dict(prompt=tokens,temperature=0,top_k=1,n_predict=16,seed=820411,cache_prompt=False,stream=False,grammar=GRAMMAR)
                errors=[]
                record=dict(message_sha=message_sha,token_sha=token_sha,request_tokens=budget,errors=errors,
                            text="",output_tokens=0,model_input=None)
                start=time.perf_counter()
                for attempt in range(3):
                    try:
                        res=local.post("/completion",params,timeout=90)
                        assert res["tokens_evaluated"]==budget and res["timings"]["cache_n"]==0
                        record.update(text=res["content"],output_tokens=res["tokens_predicted"],model_input=res["tokens_evaluated"])
                        break
                    except (TimeoutError,URLError) as exc:
                        errors.append(type(exc).__name__)
                record["seconds"]=round(time.perf_counter()-start,6)
                with journal.open("ab") as f:
                    f.write((json.dumps([k,record],sort_keys=True)+"\n").encode())
                    f.flush()
                calls[k]=record
                if len(calls)%15==0:
                    print("Calls",len(calls),flush=True)
    write("calls.json.gz",calls,verify=(HERE/"calls.json.gz").exists())
    write("predictions.json.gz",assemble(x,calls),verify=(HERE/"predictions.json.gz").exists())
    write("seal.json",{name:h((HERE/name).read_bytes()) for name in CORE})
    journal.unlink(missing_ok=True)

def verify():
    seal=read("seal.json")
    assert set(seal)==set(CORE)
    for name,pin in seal.items():
        assert h((HERE/name).read_bytes())==pin,name
    assert assemble(read("inputs.json.gz"),read("calls.json.gz"))==read("predictions.json.gz")
    print("135 raw local outputs aligned to all 15 archived questions and original lexical adapters")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    if cli.parse_args().verify:
        verify()
    else:
        generate(read("inputs.json.gz"))
