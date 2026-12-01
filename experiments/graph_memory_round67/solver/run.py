"""Choose a real file, open only that file, and propose a one-line edit from its observed contents."""
from collections import Counter
import json
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.error import URLError

from cohort import HERE,MODES,REPO,build,h,issue,observe,read,save
PREV=HERE.parents[1]/"graph_memory_round65/reader"
sys.path.insert(0,str(PREV))
import reader as prev
local=prev.local
SEED=670227
FIND="You are maintaining a Python repository. Identify the single implementation file most likely to explain the reported input/output behavior. Prior observations contain only function parameter names from an earlier inspection. Inputs are positional arguments and outputs are expected values. The reporter provides no function name. Select one listed file by its number only."
FIX="You are maintaining one Python algorithm. Given the public input/output examples and the single file you elected to read, fix its one-line defect. Return exactly N|replacement where N is the displayed physical line number and replacement is a single Python statement without indentation. Existing indentation will be preserved. Only that line may change. Do not output an explanation."
SLOT="R67_FOCAL_143f25"
NUM='root ::= [1-9] | [1-3] [0-9] | "40"'
LINE='root ::= [1-9] [0-9]? [0-9]? "|" [^\\r\\n]+ "\\n"?'

def receipts(rows,narg,mode):
    newest=list(reversed(range(len(rows))))
    if mode=="names":
        return []
    if mode=="linked":
        newest.sort(key=lambda i:rows[i]["arity"]!=narg)
    return [rows[i] for i in newest[:2]]

def display_file(path):
    with (REPO/path).open("rb") as fp: raw=fp.read(4096)
    text=raw.decode("utf8")
    keep=[]
    for i,line in enumerate(text.splitlines(),1):
        if line.startswith(('"""',"'''")):
            break
        keep.append((i,line))
    return raw,keep

def build_choices(candidates,observations,examples):
    label=json.dumps(examples,separators=(",",":"),ensure_ascii=True)
    argcount=len(examples[0][0])
    assert len(examples[1][0])==argcount
    catalog="\n".join(f"{i}. {p}" for i,p in enumerate(candidates,1))
    messages={}
    meta={}
    for mode in MODES:
        obs=receipts(observations,argcount,mode)
        grid="\n".join(r["path"]+" parameters "+r["signature"] for r in obs) or "(none)"
        messages[mode]=f"Reported examples [arguments, expected value]:\n{label}\nAvailable files:\n{catalog}\nSaved parameter observations:\n{grid}"
        meta[mode]=[r["path"] for r in obs]
    return messages,meta

def render(system,user):
    frame=local.post("/apply-template",dict(messages=[{"role":"system","content":system},{"role":"user","content":SLOT}],
                         chat_template_kwargs={"enable_thinking":False}))["prompt"]
    head,tail=frame.split(SLOT)
    return local.token(head,True)+local.token(user,False),local.token(tail,True)

def call(tokens,grammar,limit):
    assert len(tokens)+limit<=3072
    params=dict(prompt=tokens,temperature=0,top_k=1,n_predict=limit,seed=SEED,cache_prompt=False,stream=False,grammar=grammar)
    if grammar==LINE:
        params["stop"]=["\n"]
    errors=[]
    for attempt in range(3):
        try:
            t=time.perf_counter()
            response=local.post("/completion",params,timeout=90)
            assert response["tokens_evaluated"]==len(tokens) and response["timings"]["cache_n"]==0
            return dict(text=response["content"].strip(),n_input=len(tokens),n_output=response["tokens_predicted"],
                        elapsed_s=round(time.perf_counter()-t,6),token_sha=prev.encode(tokens),transport_errors=errors)
        except (URLError,TimeoutError) as e:
            errors.append(type(e).__name__)
    return dict(text="",n_input=len(tokens),n_output=0,elapsed_s=None,token_sha=prev.encode(tokens),transport_errors=errors)

def one_case(q,candidates,rows,blanks):
    examples=issue(q)
    messages,keys=build_choices(candidates,rows,examples)
    encoded={m:render(FIND,u) for m,u in messages.items()}
    width=max(len(a) for a,b in encoded.values())
    calls={}; choices={}; cache={}
    for m in sorted(MODES,key=lambda m:h("r67-order/"+q["id"]+"/"+m)):
        lead,tail=encoded[m]
        tokens=lead+blanks*(width-len(lead))+tail
        sig=prev.encode(tokens)
        if sig not in calls:
            calls[sig]=call(tokens,NUM,4)
        number=calls[sig]["text"]
        path=candidates[int(number)-1] if number.isdigit() and 1<=int(number)<=len(candidates) else None
        edit=None; patch_key=None; payload=0; raw_sha=None
        if path:
            if path not in cache:
                raw,lines=display_file(path)
                visible="\n".join(f"{k}: {line}" for k,line in lines)
                body=f"Reported examples [arguments, expected value]:\n{json.dumps(examples,ensure_ascii=True)}\nOpened {path}\n{visible}\nWrite one replacement."
                a,b=render(FIX,body)
                record=call(a+b,LINE,96)
                resp=record["text"].partition("|")
                ix=int(resp[0]) if resp[0].isdigit() else 0
                originals=dict(lines)
                val=resp[2].strip()
                proposal=None
                if ix in originals and val and "\n" not in val:
                    old=originals[ix]
                    proposal=dict(line=ix,before=old,after=old[:len(old)-len(old.lstrip())]+val)
                cache[path]=(record,proposal,len(raw),h(raw))
            record,edit,payload,raw_sha=cache[path]
            patch_key=record["token_sha"]
        choices[m]=dict(id=q["id"],mode=m,shown=keys[m],chosen=path,choice_call=sig,edit_call=patch_key,
                         source_bytes=payload,source_sha256=raw_sha,edit=edit)
    return list(choices.values()),{**calls,**{v[0]["token_sha"]:v[0] for v in cache.values()}}

def collect():
    roster=read(HERE/"roster.json")
    assert build()==roster
    obs=read(HERE/"observations.json")
    assert all(obs[q["id"]]==[observe(p) for p in q["previous"]] for q in roster["tasks"])
    if (HERE/"changes.jsonl").exists():
        raise RuntimeError("Archived predictions already exist. Use an empty results directory to regenerate.")
    assert local.filehash(local.SERVER)==prev.SERVER_SHA
    changes=[]; physical={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".local-") as tmp:
        local.HERE=Path(tmp)
        with local.local() as hw:
            save(HERE/"hardware.json",hw)
            blank=local.token(" ",False)
            assert len(blank)==1
            for i,q in enumerate(roster["tasks"],1):
                group,calls=one_case(q,roster["candidates"],obs[q["id"]],blank)
                assert physical.keys().isdisjoint(calls)
                changes.extend(group);physical.update(calls)
                print(i,"/",len(roster["tasks"]),"cases complete",flush=True)
    (HERE/"changes.jsonl").write_text("".join(json.dumps(row,sort_keys=True)+"\n" for row in changes),"utf8",newline="\n")
    save(HERE/"calls.json",physical)
    files=["run.py","grade.py","cohort.py","PROTOCOL_RU.md","roster.json","observations.json","hardware.json","changes.jsonl","calls.json"]
    save(HERE/"seal.json",dict(files={f:h((HERE/f).read_bytes()) for f in files},physical=len(physical),arms=len(changes)))
if __name__=="__main__":
    collect()
