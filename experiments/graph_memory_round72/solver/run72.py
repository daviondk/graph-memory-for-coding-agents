"""Greedy local calls on hash-sealed packets. Full third-party source is reconstructed from the pinned release."""
import argparse
import struct
import sys
import tempfile
from pathlib import Path
from util72 import HERE, LOCAL, MODES, digest, hashes, read, write

OLD=HERE.parents[1]/"graph_memory_round69/solver"
sys.path.insert(0,str(OLD))
import run69
rt=run69.runtime
rt.SEED=720317
SYSTEM=("You are correcting a Python contest submission using its prior public executions. Change exactly one executable physical "
        "source line to meet the problem specification. Input uses input() and output uses print(). Suspicious line numbers "
        "are optional hints. You may fix any line. Return only N|replacement without indentation. Original indentation is retained. "
        "Do not give an explanation, test or multiple statements.")
PUBLIC=["PROTOCOL_RU.md","release.py","util72.py","safe_runner.py","design72.py","run72.py","grade72.py","roster.json","observations.json.gz","token-index.json.gz"]
LOCAL_FILES=[".local/panel.json.gz",".local/token-plan.json.gz"]
PARENTS=[OLD/"run69.py",HERE.parents[1]/"graph_memory_round67/solver/run.py",HERE.parents[1]/"graph_memory_round65/reader/reader.py",HERE.parents[1]/"graph_memory_round64/solver/solve.py"]


def key(tokens):return digest(struct.pack("<"+str(len(tokens))+"I",*tokens))


def context(case,arm):
    source="\n".join(f"{n}. {s}" for n,s in enumerate(case["source"].splitlines(),1))
    records=[]
    for e in case["evidence"]:
        records.append(f"Input {e['x']!r} | expected {e['y']!r} | printed {e['actual'].strip()!r}")
    hints=", ".join(str(x) for x in case["selected"][arm])
    return f"Problem:\n{case['description']}\nSubmitted implementation:\n{source}\nPrior public executions:\n"+"\n".join(records)+f"\nSuspicious lines: [{hints}]\nReturn the replacement."


def launch(phase):
    before=phase=="tokenize"
    panel=read("panel.json.gz",LOCAL)
    if not before:
        seal=read("input-seal.json")
        for group in ("public","local","parents"):
            for f,h in seal[group].items():assert digest((HERE/f).read_bytes())==h,f
        assert not (HERE/"calls.json.gz").exists()
    pending="calls.partial.json.gz"
    combined=read(pending) if (HERE/pending).exists() else {}
    plans={} if before else read("token-plan.json.gz",LOCAL)
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".llama-") as temp:
        rt.local.HERE=Path(temp)
        with rt.local.local() as hw:
            if not before:
                assert (hw["model_sha256"],hw["server_sha256"])==(seal["model"],seal["server"])
                write("hardware.json",hw)
            blank=rt.local.token(" ",False); assert len(blank)==1
            for i,q in enumerate(sorted(panel),1):
                if before:
                    arms=sorted(MODES,key=lambda m:digest("R72/arm/"+q+"/"+m))
                    texts={m:context(panel[q],m) for m in arms}
                    parts={m:rt.render(SYSTEM,texts[m]) for m in arms}
                    width=max(len(h) for h,t in parts.values())
                    slots,seqs={},{}
                    for m,(head,tail) in parts.items():
                        seq=head+blank*(width-len(head))+tail
                        assert len(seq)+112<=3072,(q,len(seq))
                        h=key(seq)
                        slots[m]=dict(call=h,text_sha=digest(texts[m]),hints=panel[q]["selected"][m],unpadded=len(head)+len(tail),padded=len(seq))
                        seqs[h]=seq
                    assert len({len(v) for v in seqs.values()})==1
                    plans[q]=dict(order=arms,assignment=slots,prompts=seqs)
                elif q not in combined:
                    s=plans[q];calls={}
                    for m in s["order"]:
                        h=s["assignment"][m]["call"]
                        if h not in calls:
                            seq=s["prompts"][h];assert key(seq)==h
                            calls[h]=rt.call(seq,rt.LINE,112);assert calls[h]["token_sha"]==h
                    combined[q]=calls
                    write("partial.tmp",combined,LOCAL)
                    write(pending,combined)
                    print(i,len(panel),q,len(calls),flush=True)
    if before:
        write("token-plan.json.gz",plans,LOCAL)
        write("token-index.json.gz",{q:{k:v for k,v in s.items() if k!="prompts"} for q,s in plans.items()})
        import os
        write("input-seal.json",dict(public=hashes(PUBLIC),local=hashes(LOCAL_FILES),parents={os.path.relpath(f,HERE).replace("\\","/"):digest(f.read_bytes()) for f in PARENTS},model=hw["model_sha256"],server=hw["server_sha256"],seed=rt.SEED,cap=112))
        print("Physical inputs:",sum(len(s["prompts"]) for s in plans.values()))
    else:
        write("calls.json.gz",combined);(HERE/pending).unlink(missing_ok=True)
        write("decision-seal.json",hashes(["input-seal.json","calls.json.gz","hardware.json"]))


if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("phase",choices=["tokenize","generate"]);launch(cli.parse_args().phase)
