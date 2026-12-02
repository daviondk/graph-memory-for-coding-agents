"""Run one-file choices through the pinned local Qwen GGUF. No test or grade inputs."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from cards import HERE,MODES,SYSTEM,archive,digest,display_order,encode,prompt,public

sys.path.insert(0,str(HERE.parents[1]/"graph_memory_round69/solver"))
import run69
rt=run69.runtime
rt.SEED=76013


def checkpoint(path,data):
    temp=path.with_suffix(".tmp")
    temp.write_bytes(gzip.compress(encode(data),compresslevel=2,mtime=0))
    temp.replace(path)


def run():
    assert not (HERE/"decisions.json.gz").exists(), "Use a separate checkout for a fresh inference run."
    data=json.loads(subprocess.check_output([sys.executable,"-B",str(HERE/"project_cards.py"),"--private-stdout"]))
    projections=json.loads(gzip.decompress((HERE/"inputs.json.gz").read_bytes()))
    assert [public(r) for r in data]==projections
    key=digest(encode([digest((HERE/n).read_bytes()) for n in ("inputs.json.gz","PROTOCOL_RU.md","infer.py","cards.py")]))
    temp_state=HERE/".running.json.gz"
    state=json.loads(gzip.decompress(temp_state.read_bytes())) if temp_state.exists() else {"input_sha":key,"rows":{},"calls":{}}
    assert state["input_sha"]==key
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".gpu-") as directory:
        rt.local.HERE=Path(directory)
        with rt.local.local() as hw:
            (HERE/"hardware.json").write_bytes((json.dumps(hw,sort_keys=True,indent=2)+"\n").encode())
            blank=rt.local.token(" ",False)
            assert len(blank)==1
            for n,row in enumerate(data,1):
                iid=row["id"]
                if iid in state["rows"]:continue
                choices={}
                for layout in ("A","B"):
                    files=display_order(row,layout)
                    selections={}
                    choices[layout]=selections
                    if len(files)<=1:
                        for m in MODES:
                            selections[m]={"file":digest(files[0])[:16] if files else None,"call":None,"unpadded":0}
                        continue
                    rendered={m:rt.render(SYSTEM,prompt(row,layout,m)) for m in MODES}
                    length=max(len(head)+len(end) for head,end in rendered.values())
                    for m in sorted(MODES,key=lambda mode:digest(iid+"|"+layout+"|"+mode)):
                        a,b=rendered[m]
                        seq=a+blank*(length-len(a)-len(b))+b
                        token_sha=rt.prev.encode(seq)
                        if token_sha not in state["calls"]:
                            grammar='root ::= '+' | '.join('"'+str(i)+'"' for i in range(1,len(files)+1))
                            answer=rt.call(seq,grammar,4)
                            assert answer["token_sha"]==token_sha
                            state["calls"][token_sha]=answer
                        reply=state["calls"][token_sha]["text"]
                        selected=digest(files[int(reply)-1])[:16] if reply in {str(i) for i in range(1,len(files)+1)} else None
                        selections[m]={"file":selected,"call":token_sha,"unpadded":len(a)+len(b)}
                state["rows"][iid]=choices
                checkpoint(temp_state,state)
                if n%10==0 or n==len(data):print(f"{n}/{len(data)} assignments; {len(state['calls'])} physical calls",flush=True)
    archive(HERE/"decisions.json.gz",state["rows"])
    archive(HERE/"calls.json.gz",state["calls"])
    print("sealed",digest((HERE/"decisions.json.gz").read_bytes()),flush=True)
    temp_state.unlink()


if __name__=="__main__":
    run()
