"""Independent, equal-token, greedy completions from a pinned, private localhost model process."""
import argparse
from contextlib import contextmanager
import gzip
from hashlib import file_digest,sha256
import json
from pathlib import Path
import socket
import struct
import subprocess
import time
from urllib.request import Request,urlopen
from urllib.error import URLError

from design import HERE, filehash, read, save

RUNTIME=Path("D:/CodexResearch/x20-qwen38-27b")
GGUF=RUNTIME/"Qwen3.8-27B-UD-Q4_K_M.gguf"
SERVER=RUNTIME/"bin/llama-server.exe"
MODEL="1bce504dfecd84153666928a41d8a66706f0158d3a317bc5196b72819d7dc529"
URL="http://127.0.0.1:18864"
PARAMS=dict(temperature=0,top_k=1,seed=64029,n_predict=512,cache_prompt=False,stream=False)
SYSTEM=("Implement the specified public Python function in its existing module. Return only one complete Python "
        "function definition, with no prose or tests. You may use the module's existing helpers and standard "
        "library imports inside the function. Follow the supplied contract.")
SENTINEL="R64_EVIDENCE_SLOT_d0abb2e824cb"


def post(route,obj=None,timeout=60):
    data=json.dumps(obj).encode() if obj is not None else None
    with urlopen(Request(URL+route,data=data,headers={"Content-Type":"application/json"}),timeout=timeout) as f:
        return json.load(f)


def gpu_info():
    args=["nvidia-smi","--query-gpu=name,memory.free,driver_version","--format=csv,noheader,nounits"]
    return subprocess.check_output(args,encoding="utf-8").strip()


@contextmanager
def local():
    with socket.socket() as test:
        test.bind(("127.0.0.1",18864))
    compute=subprocess.check_output(["nvidia-smi","--query-compute-apps=process_name","--format=csv,noheader"],
                                    encoding="utf-8",errors="replace").lower()
    if any(x in compute for x in ("llama","python.exe","ollama")):
        raise RuntimeError("another inference or compute process is using GPU")
    gpu=gpu_info()
    if int(gpu.split(",")[-2].strip())<19000:
        raise RuntimeError("insufficient free VRAM for this model")
    with GGUF.open("rb") as f:
        assert file_digest(f,"sha256").hexdigest()==MODEL
    args=["-m",str(GGUF),"--alias","qwen-r64","--host","127.0.0.1","--port","18864","--parallel","1",
          "--ctx-size","3072","--n-gpu-layers","all","--flash-attn","on","--cache-type-k","q8_0","--cache-type-v","q8_0",
          "--batch-size","128","--ubatch-size","64","--cache-ram","0","--jinja"]
    with (HERE/"runtime.log").open("ab") as log:
        proc=subprocess.Popen([str(SERVER),*args],stdout=log,stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            end=time.monotonic()+180
            while time.monotonic()<end:
                if proc.poll() is not None:
                    raise RuntimeError(f"server exited {proc.returncode}")
                try:
                    if post("/health",timeout=1).get("status")=="ok":
                        break
                except (URLError,TimeoutError):
                    pass
                time.sleep(.5)
            else:
                raise TimeoutError("model initialization")
            yield dict(gpu_before=gpu,gpu_during=gpu_info(),server_sha256=filehash(SERVER),model_sha256=MODEL,
                       runtime_pin=read(RUNTIME/"runtime_receipt.json"),server_args=args,models=post("/v1/models"))
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def token(text,special=False):
    return post("/tokenize",dict(content=text,parse_special=special,add_special=False))["tokens"]


def prompt_plan(selected):
    plan={}
    for q,r in selected.items():
        task=r["task"]
        messages=[{"role":"system","content":SYSTEM},{"role":"user","content":
            "Repository: "+task["repo"]+"\nModule: "+task["path"]+"\nContract:\n"+task["question"]+
            "\nPreviously observed test excerpt:\n"+SENTINEL}]
        template=post("/apply-template",dict(messages=messages,chat_template_kwargs={"enable_thinking":False}))["prompt"]
        pre,postfix=template.split(SENTINEL)
        # Native token arrays expose the evidence slot and force exactly equal inputs in each pair.
        prefix=token(pre,True)
        suffix=token(postfix,True)
        fragments={a:token(card["path"]+" / "+card["address"]+"\n"+card["text"]) for a,card in r["arms"].items()}
        width=min(192,*(len(part) for part in fragments.values()))
        assert width>0
        arms={}
        for a,part in fragments.items():
            seq=prefix+part[:width]+suffix
            assert len(seq)+PARAMS["n_predict"]<3072
            arms[a]=dict(tokens=seq,n=len(seq),evidence_tokens=width,sha256=sha256(struct.pack(f"<{len(seq)}I",*seq)).hexdigest(),
                         visible=post("/detokenize",dict(tokens=part[:width]))["content"])
        assert arms["base"]["n"]==arms["graph"]["n"]
        plan[q]=dict(arms=arms,template_sha256=sha256(template.encode()).hexdigest(),assistant_prefix=postfix)
    return plan


def run():
    seal=read(HERE/"selection-seal.json")
    assert all(filehash(HERE/f)==v for f,v in seal.items() if f!="inputs")
    chosen=read(HERE/"selected.json.gz")
    order=read(HERE/"selection.json")["ordered_execution"]
    with local() as hardware:
        plan=prompt_plan(chosen)
        order=[(q,a) for j,q in enumerate(order) for a in (("base","graph") if j%2==0 else ("graph","base"))]
        if (HERE/"prompts.json.gz").exists():
            assert read(HERE/"prompts.json.gz")==plan
        else:
            save("prompts.json.gz",plan)
        static=dict(prompts_sha256=filehash(HERE/"prompts.json.gz"),selection_seal=filehash(HERE/"selection-seal.json"),
                    model=MODEL,server=hardware["server_sha256"],code=filehash(HERE/"solve.py"),order=order,params=PARAMS)
        if (HERE/"generation-plan.json").exists():
            assert read(HERE/"generation-plan.json")==json.loads(json.dumps(static))
        else:
            save("generation-plan.json",static)
        save("hardware.json",hardware)
        answers={}
        ledger=HERE/"generations.jsonl"
        if ledger.exists():
            for record in map(json.loads,ledger.read_bytes().splitlines()):
                assert (record["q"],record["arm"]) not in answers
                answers[record["q"],record["arm"]]=record
        print("Model ready, sealed",len(plan),"pairs;",sum(r["arms"]["base"]["sha256"]!=r["arms"]["graph"]["sha256"] for r in plan.values()),"different.",flush=True)
        for pos,(q,a) in enumerate(order,1):
            slot=plan[q]["arms"][a]
            if (q,a) in answers:
                assert answers[q,a]["prompt"]==slot["sha256"]
                continue
            errors=[]
            item=dict(q=q,arm=a,prompt=slot["sha256"],input_tokens=slot["n"])
            for attempt in range(3):
                start=time.monotonic()
                try:
                    result=post("/completion",dict(PARAMS,prompt=slot["tokens"]),timeout=180)
                    assert result["tokens_evaluated"]==slot["n"]
                    item.update(content=result["content"],generated_tokens=result["tokens_predicted"],
                                stop=result.get("stop_type"),timings=result.get("timings"),
                                elapsed_s=round(time.monotonic()-start,4),tokens_evaluated=result["tokens_evaluated"])
                    break
                except (URLError,TimeoutError) as err:
                    errors.append(type(err).__name__+": "+str(err)[:160])
            item["transport_errors"]=errors
            with ledger.open("a",encoding="utf-8",newline="\n") as f:
                f.write(json.dumps(item,ensure_ascii=True,separators=(",",":"))+"\n")
            answers[q,a]=item
            print(f"{pos}/{len(order)}",q.rsplit("|",1)[1],a,item.get("generated_tokens"),item.get("stop"),flush=True)
    save("generation-seal.json",dict(answers=filehash(HERE/"generations.jsonl"),plan=filehash(HERE/"generation-plan.json"),
                                     count=len(answers),successful=sum("content" in r for r in answers.values())))


if __name__=="__main__":
    run()
