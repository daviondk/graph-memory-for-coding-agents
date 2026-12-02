"""Two phases: freeze exact model tokens, then generate without any access to grading data."""
import argparse
import json
import struct
import tempfile
from pathlib import Path
from common import HERE, OLD, MODES, digest, read, write
import run69 as previous

runtime=previous.runtime
runtime.SEED=690317


def token_key(seq):
    return digest(struct.pack("<"+str(len(seq))+"I",*seq))


def tokenize():
    panel=read("panel.json.gz")
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".llama-") as temp:
        runtime.local.HERE=Path(temp)
        with runtime.local.local() as hw:
            blank=runtime.local.token(" ",False)
            assert len(blank)==1
            cases={}
            for c in panel:
                texts={m:previous.user_text(c,c["selected"][m]) for m in MODES}
                chunks={m:runtime.render(previous.SYSTEM,u) for m,u in texts.items()}
                width=max(len(a) for a,b in chunks.values())
                unique,assn={},{}
                for m in sorted(MODES,key=lambda mode:digest("R69/order/"+c["id"]+mode)):
                    a,b=chunks[m]
                    seq=a+blank*(width-len(a))+b
                    assert len(seq)+96<=3072
                    key=token_key(seq)
                    unique[key]=seq
                    assn[m]=dict(call=key,unpadded=len(a)+len(b),input_text_sha256=digest(texts[m]),records=c["selected"][m])
                cases[c["id"]]=dict(order=sorted(assn,key=lambda m:digest("R69/order/"+c["id"]+m)),assignment=assn,prompts=unique)
    write("token-plan.json.gz",cases)
    local_files=("PROTOCOL_RU.md","common.py","cohort69.py","generate69.py","roster.json","panel.json.gz","token-plan.json.gz")
    parent_files=("run69.py","design69.py","safe69.py","grade69.py")
    write("input-seal.json",dict(files={f:digest((HERE/f).read_bytes()) for f in local_files},
                                 parent_files={f:digest((OLD/f).read_bytes()) for f in parent_files},
                                 model=hw["model_sha256"],server=hw["server_sha256"],seed=runtime.SEED,cap=96))
    print("Selected",len(cases),"cases, independent inference prompts",sum(len(c["prompts"]) for c in cases.values()),
          "input tokens",sum(len(s) for c in cases.values() for s in c["prompts"].values()))


def generate():
    seal=read("input-seal.json")
    assert all(digest((HERE/f).read_bytes())==h for f,h in seal["files"].items())
    assert all(digest((OLD/f).read_bytes())==h for f,h in seal["parent_files"].items())
    assert not (HERE/"decisions.json").exists(), "Already sealed"
    order=read("roster.json")["selected"]
    grouped=read("token-plan.json.gz")
    checkpoint=HERE/"inference.partial.json"
    combined=json.loads(checkpoint.read_text("utf8")) if checkpoint.exists() else {}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".llama-") as temp:
        runtime.local.HERE=Path(temp)
        with runtime.local.local() as hw:
            assert (hw["model_sha256"],hw["server_sha256"])==(seal["model"],seal["server"])
            write("hardware.json",hw)
            for i,q in enumerate(order,1):
                if q in combined:
                    continue
                plan=grouped[q]
                calls={}
                for m in plan["order"]:
                    key=plan["assignment"][m]["call"]
                    if key not in calls:
                        tokens=plan["prompts"][key]
                        assert token_key(tokens)==key
                        ans=runtime.call(tokens,runtime.LINE,96)
                        assert ans["token_sha"]==key
                        calls[key]=ans
                combined[q]=dict(assignment=plan["assignment"],calls=calls)
                tmp=checkpoint.with_suffix(".tmp")
                tmp.write_text(json.dumps(combined,sort_keys=True),encoding="utf-8")
                tmp.replace(checkpoint)
                print(f"{i}/{len(order)}: {q}, {len(calls)} calls",flush=True)
    write("decisions.json",combined)
    checkpoint.unlink(missing_ok=True)
    names=("PROTOCOL_RU.md","input-seal.json","cohort69.py","generate69.py","panel.json.gz","roster.json","token-plan.json.gz",
           "hardware.json","decisions.json","score69.py")
    write("decision-seal.json",{f:digest((HERE/f).read_bytes()) for f in names})


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("phase",choices=["tokenize","generate"])
    options=cli.parse_args()
    (tokenize if options.phase=="tokenize" else generate)()
