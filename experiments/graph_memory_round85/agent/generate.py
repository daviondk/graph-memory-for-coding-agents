"""Produce or replay a strictly parent-only frozen run."""
import argparse
from functools import lru_cache
import os
from pathlib import Path
import struct
import sys
import time

from source import ARM,HERE,TASKS,apply,h,memories,read,scene,selections,store,translate

SEED=850317
BASE=HERE.parents[1]/"graph_memory_round64"/"solver"
FILES=("PROTOCOL_RU.md","tasks.json","source.py","generate.py","hardware.json","trajectories.json.gz","calls.json.gz")
LET="ABCDEFGHIJKLMNOPQRSTUVWXYZ"
EDIT_GRAMMAR=r'''root ::= "[" space (edit (space "," space edit)? (space "," space edit)?)? space "]"
edit ::= "[" space "\"" [AB] "\"" space "," space number space "," space number space "," space string space "]"
number ::= [1-9] [0-9]*
string ::= "\"" ([^"\\\x00-\x1F] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F]{4}))* "\""
space ::= [ \t\n\r]*'''
SYSTEM={"plan":"You are investigating a normal Python collections bug in an existing public package. Select three different literal search terms whose file matches might help you debug it. Reply with three menu letters separated by commas.",
        "route":"You are debugging a public Python library. You already have the first named definition. Select the most useful additional definition to inspect when fixing the reported behavior. Files are searchable even when absent from the returned file history. Return one menu letter.",
        "edit":'Fix the reported Python behavior in the displayed original source. Lines start with a line number and |, which are not part of the code. Reply ONLY with a JSON array containing up to three edits: ["A" or "B", first_line_number, last_line_number, "replacement code including original indentation"]. Replace inclusive existing lines. Use \\n inside JSON strings for multiple lines. Use [] only when no visible change is appropriate. Preserve unrelated behavior. Docstrings have been omitted; you may replace only visible consecutive source lines.'}

def call_digest(tokens):
    return h(struct.pack(f"<{len(tokens)}I",*tokens))

class Inference:
    def __init__(self,local):
        self.local=local
        self.tok=lru_cache(maxsize=24000)(lambda s:tuple(local.token(s)))
        self.frames={}
        for stage,system in SYSTEM.items():
            sentinel="R85__bounded_evidence_slot"
            template=local.post("/apply-template",{"messages":[{"role":"system","content":system},{"role":"user","content":sentinel}],
                       "chat_template_kwargs":{"enable_thinking":False}})["prompt"]
            pre,after=template.split(sentinel)
            self.frames[stage]=(tuple(local.token(pre,True)),tuple(local.token(after,True)))
        self.blank=self.tok(" ")
        assert len(self.blank)==1
        self.journal=HERE/".calls.jsonl"
        self.calls={}
        if self.journal.exists():
            import json
            self.calls={v["key"]:v for v in map(json.loads,self.journal.read_bytes().splitlines())}

    def call(self,task,stage,parts,grammar,n_predict):
        import json
        budget=2400 if stage=="edit" else 1280
        head,tail=self.frames[stage]
        body=tuple(t for part in parts for t in (self.tok(part) if isinstance(part,str) else part))
        extra=budget-len(head)-len(body)-len(tail)
        assert extra>=0,(task,stage,extra)
        tokens=head+self.blank*extra+body+tail
        sig=call_digest(tokens)
        key=task+"|"+stage+"|"+sig
        if key not in self.calls:
            start=time.monotonic()
            ans=self.local.post("/completion",dict(prompt=tokens,temperature=0,top_k=1,n_predict=n_predict,grammar=grammar,
                                cache_prompt=False,stream=False,seed=SEED),timeout=180)
            t=ans["timings"]
            assert ans["tokens_evaluated"]==budget and t.get("cache_n",0)==0
            rec=dict(key=key,prompt_sha=sig,budget=budget,prompt_ms=t.get("prompt_ms"),decode_ms=t.get("predicted_ms"),
                     generated=ans["tokens_predicted"],cached=t.get("cache_n"),reply=ans["content"],
                     stop=ans.get("stop_type"),seconds=round(time.monotonic()-start,4))
            with self.journal.open("ab") as f:
                f.write((json.dumps(rec)+"\n").encode())
                f.flush()
            self.calls[key]=rec
        return key,self.calls[key]["reply"]

def generate():
    assert not (HERE/"seal.json").exists()
    sys.path.insert(0,str(BASE))
    import solve as local
    class NoLog:
        def __truediv__(self,key):
            assert key=="runtime.log"
            return Path(os.devnull)
    local.HERE=NoLog()
    records=[]
    with local.local() as hw:
        engine=Inference(local)
        store("hardware.json",dict(**hw,python=sys.version,seed=SEED,greedy=True,cache_prompt=False))
        for task in TASKS:
            raw,files,defs,rank,order,menu,candidates=scene(task)
            name,issue=task["id"],task["issue"]
            opening=order[0]
            hdr="User-reported behavior: "+issue+"\nAlready opened: "+opening+"\n"
            suggested="\n".join(f"{letter} {term}" for letter,term in zip(LET,menu))
            plan_key,answer=engine.call(name,"plan",[hdr+"Relevant source symbols: "+", ".join(defs[k]["qual"] for k in order[:10])+
                 "\nSearch menu:\n"+suggested],"root ::= [A-R] \",\" [A-R] \",\" [A-R]",12)
            terms=selections(answer,menu)
            groups,mem=memories(task,files,defs,rank,order,terms)
            common=hdr+"Three literal searches in order: "+", ".join(terms)+"\nReturned file groups:\n"
            which=sorted(ARM,key=lambda a:h(name+"|order|"+a))
            views={}
            def view(k):
                if k not in views:
                    d=defs[k]
                    nums=d["lines"]
                    # Prefer the start and the implementation body. Docstring lines are already absent.
                    accepted=[]
                    used=0
                    for i in nums:
                        line=f"{i}|{files[d['path']][i-1]}\n"
                        tok=engine.tok(line)
                        if used+len(tok)>780:
                            break
                        used+=len(tok)
                        accepted.append(i)
                    views[k]=accepted
                return views[k]
            result={}
            for arm in which:
                text="\n".join(" ".join(g) for g in mem[arm]) or "(none)"
                memory=engine.tok(text)[:220]
                routes=[]
                choices=[]
                for listing in (candidates,candidates[::-1]):
                    options="\n".join(f"{LET[i]} {k}" for i,k in enumerate(listing))
                    key,ans=engine.call(name,"route",[common,memory,"\nAdditional definitions:\n"+options],
                                        "root ::= [A-"+LET[len(listing)-1]+"]",4)
                    routes.append(key)
                    val=ans.strip()
                    choices.append(listing[LET.index(val)] if len(val)==1 and val in LET[:len(listing)] else None)
                second=choices[0] if choices[0] and choices[0]==choices[1] else order[1]
                shown=[opening,second]
                if int(h(name+"|edit")[:8],16)%2:
                    shown.reverse()
                parts=[common,memory,"\nOriginal source windows:\n"]
                slots={}
                for label,k in zip("AB",shown):
                    d=defs[k]
                    ids=view(k)
                    parts.append(f"\n{label} {k}\n")
                    parts.extend(f"{i}|{files[d['path']][i-1]}\n" for i in ids)
                    slots[label]=(d["path"],ids)
                key,reply=engine.call(name,"edit",parts,EDIT_GRAMMAR,512)
                edits,status=translate(reply,slots,raw)
                result[arm]=dict(route=routes,choices=choices,second=second,editor=key,windows=shown,edits=edits,status=status)
            records.append(dict(id=name,source_sha={k:h(s) for k,s in raw.items()},opening=opening,term_menu=menu,
                      candidates=candidates,planner=plan_key,terms=terms,groups=groups,memory=mem,views=views,arms=result))
            store(".progress.json.gz",records)
            print(name,len(engine.calls),{a:r["status"] for a,r in result.items()},flush=True)
        calls=engine.calls
    store("trajectories.json.gz",records)
    store("calls.json.gz",calls)
    store("seal.json",{"files":{f:h((HERE/f).read_bytes()) for f in FILES},"logical_calls":len(records)*10,"physical_calls":len(calls)})
    (HERE/".progress.json.gz").unlink()
    (HERE/".calls.jsonl").unlink()
    verify()

def verify():
    seal=read("seal.json")
    assert set(FILES)==set(seal["files"])
    assert all(v==h((HERE/k).read_bytes()) for k,v in seal["files"].items())
    calls=read("calls.json.gz")
    rows=read("trajectories.json.gz")
    assert len(rows)==len(TASKS)==12 and len(calls)==seal["physical_calls"]
    used=[]
    for t,r in zip(TASKS,rows):
        raw,files,defs,rank,order,menu,candidates=scene(t)
        assert r["id"]==t["id"] and r["source_sha"]=={k:h(s) for k,s in raw.items()}
        assert (r["opening"],r["term_menu"],r["candidates"])==(order[0],menu,candidates)
        used.append(r["planner"])
        terms=selections(calls[r["planner"]]["reply"],menu)
        assert terms==r["terms"] and memories(t,files,defs,rank,order,terms)==(r["groups"],r["memory"])
        for arm,a in r["arms"].items():
            choices=[]
            for key,listing in zip(a["route"],(candidates,candidates[::-1])):
                ans=calls[key]["reply"].strip()
                choices.append(listing[LET.index(ans)] if len(ans)==1 and ans in LET[:len(listing)] else None)
            assert choices==a["choices"] and a["second"]==(choices[0] if choices[0] and choices[0]==choices[1] else order[1])
            assert sorted(a["windows"])==sorted([order[0],a["second"]])
            slots={}
            for label,k in zip("AB",a["windows"]):
                ids=r["views"][k]
                assert ids==defs[k]["lines"][:len(ids)]
                slots[label]=(defs[k]["path"],ids)
            assert translate(calls[a["editor"]]["reply"],slots,raw)==(a["edits"],a["status"])
            used.extend(a["route"]+[a["editor"]])
    assert len(used)==120 and set(used)==set(calls)
    assert all(c["cached"]==0 and c["budget"] in (1280,2400) for c in calls.values())
    print(f"Verified 12 blind parents, {len(used)} logical and {len(calls)} native Qwen completions.")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    g=cli.add_mutually_exclusive_group(required=True)
    g.add_argument("--verify",action="store_true")
    g.add_argument("--generate",action="store_true")
    args=cli.parse_args()
    if not __debug__:
        cli.error("requires assertions")
    generate() if args.generate else verify()

