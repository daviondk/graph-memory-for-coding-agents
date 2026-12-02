"""Run frozen digit-only prompts on a private localhost server. No relationship tables are loaded."""
from contextlib import contextmanager
from hashlib import file_digest
import gzip
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request,urlopen

from packs import HERE,SYSTEM,PARAMS,build,load,sha

RUNTIME=Path("D:/CodexResearch/x20-qwen38-27b")
SERVER=RUNTIME/"bin/llama-server.exe"
MODEL=RUNTIME/"Qwen3.8-27B-UD-Q4_K_M.gguf"
PORT=18864
CTX=12288
SENTINEL="R72_LOCAL_READER_BODY_a135be"


def api(route,payload=None,timeout=240):
    b=json.dumps(payload).encode() if payload is not None else None
    r=Request("http://127.0.0.1:"+str(PORT)+route,data=b,headers={"Content-Type":"application/json"})
    with urlopen(r,timeout=timeout) as stream:
        return json.load(stream)


def token(s,special):
    return api("/tokenize",dict(content=s,parse_special=special,add_special=False))["tokens"]


def gpu():
    return subprocess.check_output(["nvidia-smi","--query-gpu=name,memory.free,driver_version",
                                    "--format=csv,noheader,nounits"],encoding="utf-8").strip()


@contextmanager
def local(model_sha):
    with socket.socket() as test:
        test.bind(("127.0.0.1",PORT))
    before=gpu()
    if int(before.split(",")[-2].strip())<19000:
        raise RuntimeError("The scheduled GPU is in use")
    with MODEL.open("rb") as f:
        assert file_digest(f,"sha256").hexdigest()==model_sha
    with SERVER.open("rb") as f:
        server_sha=file_digest(f,"sha256").hexdigest()
    assert server_sha=="d6ee4c17db5b9bbbacb523c5fa1e8b6103fa25adbf8cf10a67a96e681da659de"
    args=["-m",str(MODEL),"--alias","qwen-r72","--host","127.0.0.1","--port",str(PORT),"--parallel","1",
          "--ctx-size",str(CTX),"--n-gpu-layers","all","--flash-attn","on","--cache-type-k","q8_0","--cache-type-v","q8_0",
          "--batch-size","1024","--ubatch-size","256","--cache-ram","0","--jinja"]
    with tempfile.TemporaryFile(dir=HERE) as log:
        p=subprocess.Popen([str(SERVER),*args],stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            for _ in range(360):
                if p.poll() is not None:
                    log.seek(0)
                    raise RuntimeError("Local model initialization failed: "+log.read()[-900:].decode(errors="replace"))
                try:
                    if api("/health",timeout=1).get("status")=="ok":
                        break
                except (URLError,TimeoutError):
                    pass
                time.sleep(.5)
            else:
                raise TimeoutError("Local model did not become ready")
            yield dict(gpu_before=before,gpu_during=gpu(),model_sha256=model_sha,server_sha256=server_sha,
                       args=args,release=load(RUNTIME/"runtime_receipt.json")["tag"])
        finally:
            p.terminate()
            try:
                p.wait(timeout=12)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


def main():
    plan,contents=build()
    assert plan==load(HERE/"packs.json.gz")
    answers=HERE/"answers.jsonl"
    prior={r["pack"]:r for r in map(json.loads,answers.read_bytes().splitlines())} if answers.exists() else {}
    assert set(prior)<=set(contents)
    if prior.keys()==contents.keys():
        return
    with local(plan["model_sha"]) as info:
        template=api("/apply-template",dict(messages=[{"role":"system","content":SYSTEM},{"role":"user","content":SENTINEL}],
                                            chat_template_kwargs={"enable_thinking":False}))["prompt"]
        pre,post=template.split(SENTINEL)
        A,B=token(pre,True),token(post,True)
        info["template_sha256"]=sha(template.encode())
        seqs={}
        for id,msg in contents.items():
            seqs[id]=A+token(msg,False)+B
        assert all(len(s)+PARAMS["n_predict"]<=CTX for s in seqs.values())
        info["min_tokens"]=min(map(len,seqs.values()))
        info["max_tokens"]=max(map(len,seqs.values()))
        (HERE/"runtime.json").write_text(json.dumps(info,sort_keys=True,indent=2)+"\n",encoding="utf-8",newline="\n")
        for i,k in enumerate(sorted(contents),1):
            seq=seqs[k]
            row=dict(pack=k,prompt_sha=sha(struct.pack("<"+"I"*len(seq),*seq)),input_tokens=len(seq))
            if k in prior:
                assert prior[k]["prompt_sha"]==row["prompt_sha"]
                continue
            errors=[]
            for attempt in range(3):
                start=time.perf_counter()
                try:
                    result=api("/completion",dict(PARAMS,prompt=seq))
                    answer=result["content"].strip()
                    assert result["tokens_evaluated"]==len(seq) and result["timings"]["cache_n"]==0
                    if len(answer)!=1 or answer not in "12345":
                        errors.append("invalid_digit")
                        continue
                    row.update(digit=int(answer),output_tokens=result["tokens_predicted"],timings=result["timings"],
                               elapsed_s=round(time.perf_counter()-start,6))
                    break
                except (URLError,TimeoutError) as err:
                    errors.append(type(err).__name__)
            row["errors"]=errors
            row.setdefault("digit",None)
            with answers.open("a",encoding="ascii",newline="\n") as f:
                f.write(json.dumps(row,separators=(",",":"),sort_keys=True)+"\n")
            if i%10==0 or i==len(contents):
                print(i,"/",len(seqs),flush=True)


if __name__=="__main__":
    main()
