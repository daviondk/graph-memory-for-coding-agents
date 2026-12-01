"""Run a fixed local reader on masked, true or cyclically permuted provenance. No target annotations are read."""
import argparse
import base64
import json
import time
from functools import lru_cache
from urllib.error import URLError
from prepare import ARMS,CACHE,HERE,PRIOR,load,previous

local=previous.local
LEGEND=("\nFile evidence in candidate order. Direct import is 1 if the previously inspected file explicitly imports this path "
        "in its first 4096 bytes, and 0 if no such import was recorded. History counts pairs of an imported file and a prior "
        "commit in which it changed together with this candidate. Direct imports receive no additional history count. "
        "A question mark means the evidence is unavailable.\n")
FINISH="\n"+previous.SUFFIX


def labels(pairs,arm):
    if arm=="real":
        return pairs
    if arm=="permuted":
        return pairs[1:]+pairs[:1]
    if arm=="masked":
        return [["?","?"] for _ in pairs]
    raise ValueError(arm)


@lru_cache(maxsize=6000)
def token(text,special=False):
    return local.token(text,special)


def plan():
    cs=load(HERE/"cards.json.gz");sources=load(CACHE/"contexts.json.gz")
    old=load(PRIOR/"packs.json"); template=local.post("/apply-template",dict(messages=[{"role":"system","content":previous.SYSTEM},{"role":"user","content":previous.SENTINEL}],
                         chat_template_kwargs={"enable_thinking":False}))["prompt"]
    assert previous.digest(template)==old["common_template_sha256"]
    head,tail=template.split(previous.SENTINEL)
    left,right=token(head,True),token(tail,True)
    cases={};packs={};payloads={}
    for q,c in sorted(cs.items()):
        prior=old["issues"][q]
        title,nt=previous.clip(sources[q]["issue"],480)
        raw=base64.b64decode(sources[q]["excerpt"])
        visible,ne=previous.clip(raw.decode("utf8","replace"),256) if sources[q]["status"]=="ok" else ("(No excerpt available.)",0)
        assert [previous.digest(title),nt,previous.digest(visible),ne]==[prior["visible_issue_sha256"],prior["issue_tokens"],prior["visible_excerpt_sha256"],prior["excerpt_tokens"]]
        common=(f"Repository: {prior['project']}\nIssue report (possibly truncated):\n{title}\n"
                f"Previously inspected file: {c['first']}\nIts opening excerpt (possibly truncated):\n{visible}\nCandidate files for the next inspection:\n")
        assert previous.digest(common)==prior["common_sha256"]
        grid="\n".join(f"{i}. {path}" for i,path in enumerate(c["paths"],1))
        plain=common+grid+FINISH
        plainseq=left+token(plain,False)+right
        oldpack=old["packs"][c["prior_pack"]]
        assert [previous.encode(plainseq),previous.digest(head+plain+tail),len(plainseq)]==[oldpack["token_sha256"],oldpack["rendered_sha256"],oldpack["tokens"]]
        modes={};lengths=set()
        for arm in ARMS:
            pairs=labels(c["fields"],arm)
            # Fixed segmentation leaves the total length literally invariant under reassignment.
            chunks=[common+grid+LEGEND]
            for i,(direct,history) in enumerate(pairs,1):
                chunks += [f"{i}. direct=",str(direct)," history=",str(history),"\n"]
            chunks.append(previous.SUFFIX)
            for x in {str(v) for vpair in pairs for v in vpair}:
                assert len(token(x))==1,(q,x)
            seq=left+sum((token(s) for s in chunks),[])+right
            lengths.add(len(seq))
            assert len(seq)+previous.PARAMS["n_predict"]<=3072
            key=previous.encode(seq)
            rec=dict(id=key,q=q,n_input=len(seq),rendered_sha256=previous.digest(head+"".join(chunks)+tail))
            if key in packs:
                assert packs[key]==rec and payloads[key]==seq
            packs[key],payloads[key]=rec,seq
            modes[arm]=key
        assert len(lengths)==1
        cases[q]=dict(plain_pack=c["prior_pack"],plain_token_sha256=oldpack["token_sha256"],plain_n_input=len(plainseq),
                      modes=modes,common_sha256=prior["common_sha256"],tokens_per_new_arm=next(iter(lengths)))
    order=sorted(packs,key=lambda k:previous.stable("r66-evidence-order-v1",packs[k]["q"],k))
    return dict(cases=cases,packs=packs,order=order,params=previous.PARAMS,model=previous.MODEL_SHA,server=previous.SERVER_SHA,
                cards_sha256=previous.digest((HERE/"cards.json.gz").read_bytes()),
                protocol_sha256=previous.digest((HERE/"PROTOCOL_RU.md").read_bytes()),prior_plain_verified=len(cases)),payloads


def run():
    assert local.filehash(local.SERVER)==previous.SERVER_SHA and local.MODEL==previous.MODEL_SHA
    logs=CACHE/"runtime";logs.mkdir(parents=True,exist_ok=True)
    local.HERE=logs
    with local.local() as hw:
        manifest,tokens=plan()
        previous.save(HERE/"packs.json",manifest)
        if not (HERE/"hardware.json").exists():
            previous.save(HERE/"hardware.json",hw)
        else:
            assert load(HERE/"hardware.json")["model_sha256"]==hw["model_sha256"]
        f=HERE/"answers.jsonl"
        done=[json.loads(line) for line in f.read_bytes().splitlines()] if f.exists() else []
        assert [r["id"] for r in done]==manifest["order"][:len(done)]
        print("Ready",len(manifest["order"]),"physical prompts,",len(done),"already saved",flush=True)
        for i,k in enumerate(manifest["order"]):
            if i<len(done):
                continue
            errors=[];seq=tokens[k]
            result=dict(id=k,n_input=len(seq),digit=None)
            for attempt in range(3):
                start=time.perf_counter()
                try:
                    rep=local.post("/completion",dict(previous.PARAMS,prompt=seq),timeout=120)
                    ans=rep["content"].strip()
                    assert rep["tokens_evaluated"]==len(seq) and rep["timings"]["cache_n"]==0
                    result.update(digit=int(ans) if len(ans)==1 and ans in "12345" else None,n_output=rep["tokens_predicted"],
                                  stop=rep.get("stop_type"),timings=rep["timings"],elapsed_s=round(time.perf_counter()-start,6))
                    break
                except (TimeoutError,URLError) as exc:
                    errors.append(type(exc).__name__)
            result["transport_errors"]=errors
            with f.open("a",encoding="ascii",newline="\n") as out:
                out.write(json.dumps(result,sort_keys=True,separators=(",",":"))+"\n")
            if (i+1)%25==0 or i+1==len(manifest["order"]):
                print(i+1,"/",len(manifest["order"]),flush=True)
    rows=[json.loads(line) for line in f.read_bytes().splitlines()]
    assert [r["id"] for r in rows]==manifest["order"]
    previous.save(HERE/"seal.json",dict(packs=previous.digest((HERE/"packs.json").read_bytes()),answers=previous.digest(f.read_bytes()),
                      hardware=previous.digest((HERE/"hardware.json").read_bytes()),unique=len(rows),valid=sum(r["digit"] is not None for r in rows)))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--run",action="store_true",required=True)
    cli.parse_args()
    run()
