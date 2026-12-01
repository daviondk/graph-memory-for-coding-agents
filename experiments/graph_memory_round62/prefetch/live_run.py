"""Run 24 isolated Qwen episodes against a fixed, local, read-only Sphinx card tool."""
from contextlib import contextmanager
import ctypes
from hashlib import file_digest,sha256
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request,urlopen
from shared import HERE,digest,dump,read

RUNTIME=Path("D:/CodexResearch/x20-qwen38-27b")
GGUF=RUNTIME/"Qwen3.8-27B-UD-Q4_K_M.gguf"
SERVER=RUNTIME/"bin"/"llama-server.exe"
ALIAS="qwen38-27b-ud-q4km-r62"
HOST="http://127.0.0.1:18849"
PARAMS=dict(model=ALIAS,temperature=0,seed=62013,max_tokens=24,cache_prompt=False,
            chat_template_kwargs={"enable_thinking":False})
MORE="The one allowed card access is complete. Respond with exactly ANSWER Pxx N."
ARGS=["-m",str(GGUF),"--alias",ALIAS,"--host","127.0.0.1","--port","18849","--jinja","--parallel","1",
      "--ctx-size","2048","--n-gpu-layers","all","--flash-attn","on","--cache-type-k","q8_0","--cache-type-v","q8_0",
      "--batch-size","128","--ubatch-size","64","--cache-ram","0"]


def api(route,data=None,timeout=60):
    buf=json.dumps(data).encode() if data is not None else None
    with urlopen(Request(HOST+route,data=buf,headers={"Content-Type":"application/json"}),timeout=timeout) as f:
        return json.load(f)


@contextmanager
def local_server():
    # Keep a process handle and reap this server even if scoring or transport fails.
    with socket.socket() as test:
        test.bind(("127.0.0.1",18849))
    sys.path.insert(0,str(RUNTIME))
    from managed_server import headroom
    ram,commit=headroom()
    if ram<15*1024**3 or commit<25*1024**3:
        raise RuntimeError(f"Insufficient physical/commit headroom: {ram}, {commit}")
    gpu=subprocess.check_output(["nvidia-smi","--query-gpu=name,memory.free","--format=csv,noheader,nounits"]).decode().strip()
    if int(gpu.rsplit(",",1)[1])<18500:
        raise RuntimeError("Insufficient GPU headroom for the existing GGUF")
    logpath=RUNTIME/"r62-prefetch-local-server.log"
    with logpath.open("wb") as log:
        proc=subprocess.Popen([str(SERVER),*ARGS],stdout=log,stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            until=time.monotonic()+120
            while time.monotonic()<until:
                if proc.poll() is not None:
                    raise RuntimeError(f"Local server exited {proc.returncode}; see {logpath}")
                try:
                    if api("/health",timeout=1).get("status")=="ok":break
                except (URLError,TimeoutError):pass
                time.sleep(.5)
            else: raise TimeoutError("local model initialization")
            yield gpu,api("/v1/models")
        finally:
            proc.terminate()
            try: proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def call(messages):
    t0=time.monotonic()
    response=api("/v1/chat/completions",{**PARAMS,"messages":messages},timeout=90)
    choice=response["choices"][0]
    content=choice["message"].get("content") or ""
    return dict(content=content,finish_reason=choice["finish_reason"],model=response["model"],
                usage={k:response["usage"][k] for k in ("prompt_tokens","completion_tokens","total_tokens")},
                message_sha256=sha256(json.dumps(messages,sort_keys=True).encode()).hexdigest(),
                elapsed_s=round(time.monotonic()-t0,4))


def run():
    assert all(digest(HERE/n)==h for n,h in read(HERE/"live-input-seal.json").items())
    receipt=read(RUNTIME/"model_receipt.json")
    with GGUF.open("rb") as f: model_sha=file_digest(f,"sha256").hexdigest()
    assert model_sha==receipt["sha256"]
    tasks,cards=read(HERE/"live-tasks.json.gz"),read(HERE/"live-cards.json")
    runtime=dict(weights=receipt,sha256_recomputed=model_sha,executable_sha256=digest(SERVER),
                 launch_args=ARGS,generation=PARAMS,final_prompt_suffix=MORE,tool="OPEN one listed page",runner_sha256=digest(HERE/"live_run.py"))
    dump("live-configuration.json",runtime)
    result=[]
    with local_server() as (gpu,native):
        dump("live-hardware.json",dict(gpu_at_start=gpu,model_ids=[d["id"] for d in native["data"]],
             binary_version=subprocess.check_output([str(SERVER),"--version"],stderr=subprocess.STDOUT).decode("utf8",errors="replace").strip().splitlines()[-4:]))
        for task in tasks:
            arms=sorted(task["messages"],key=lambda a:sha256((task["id"]+"/"+a).encode()).digest())
            for arm in arms:
                messages=task["messages"][arm].copy()
                first=call(messages)
                action=re.fullmatch(r"OPEN (P\d{2})",first["content"].strip())
                page=action[1] if action and action[1] in cards else None
                second=None
                if page:
                    messages += [{"role":"assistant","content":first["content"]},{"role":"user","content":cards[page]["text"]+"\n"+MORE}]
                    second=call(messages)
                result.append(dict(task=task["id"],arm=arm,first=first,opened=page,second=second))
                dump("live-responses.json.gz",result)
            print("recorded paired task",task["id"],flush=True)
    assert len(result)==24
    print("All 24 episodes recorded; server stopped.")


if __name__=="__main__":
    run()
