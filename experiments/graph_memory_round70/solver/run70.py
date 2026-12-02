"""Two steps: save equal token inputs, then launch the local model on sealed tokens only."""
import argparse
import struct
import tempfile
from pathlib import Path
from design70 import HERE, OLD, MODES, digest, js, save
import run69 as shared

rt=shared.runtime
rt.SEED=700317
FILES=("PROTOCOL_RU.md","design70.py","run70.py","grade70.py","audit70.py","panel.json.gz","roster.json","token-plan.json.gz")
PARENT=("safe69.py","run69.py","design69.py","grade69.py")


def key(tokens):
    return digest(struct.pack("<"+str(len(tokens))+"I",*tokens))


def launch(phase):
    before=phase=="tokenize"
    if not before:
        seal=js("input-seal.json")
        for root, snapshot in ((HERE,seal["files"]),(OLD,seal["parent"])):
            assert all(digest((root/f).read_bytes())==h for f,h in snapshot.items())
        assert not (HERE/"decisions.json").exists(), "Already sealed"
    pending="inference.partial.json"
    combined=js(pending) if (HERE/pending).exists() else {}
    schedules={} if before else js("token-plan.json.gz")
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".llama-") as temp:
        rt.local.HERE=Path(temp)
        with rt.local.local() as hw:
            if not before:
                assert (hw["model_sha256"],hw["server_sha256"])==(seal["model"],seal["server"])
                save("hardware.json",hw)
            blank=rt.local.token(" ",False)
            assert len(blank)==1
            targets=js("panel.json.gz") if before else [{"id":x} for x in js("roster.json")["selected"]]
            for i,c in enumerate(targets,1):
                q=c["id"]
                if before:
                    arms=sorted(MODES,key=lambda m:digest("R70/arm/"+q+"/"+m))
                    texts={m:shared.user_text(c,c["selected"][m]) for m in arms}
                    parts={m:rt.render(shared.SYSTEM,texts[m]) for m in arms}
                    width=max(len(head) for head,_ in parts.values())
                    slots,seqs={},{}
                    for m,(head,tail) in parts.items():
                        seq=head+blank*(width-len(head))+tail
                        assert len(seq)+96<=3072
                        h=key(seq)
                        slots[m]=dict(call=h,text_sha=digest(texts[m]),indices=c["selected"][m],unpadded=len(head)+len(tail))
                        seqs[h]=seq
                    assert len({len(v) for v in seqs.values()})==1
                    schedules[q]=dict(order=arms,assignment=slots,prompts=seqs)
                elif q not in combined:
                    plan=schedules[q]
                    calls={}
                    for m in plan["order"]:
                        h=plan["assignment"][m]["call"]
                        if h not in calls:
                            seq=plan["prompts"][h]
                            assert key(seq)==h
                            calls[h]=rt.call(seq,rt.LINE,96)
                            assert calls[h]["token_sha"]==h
                    combined[q]=dict(assignment=plan["assignment"],calls=calls)
                    save("inference.partial.tmp",combined)
                    (HERE/"inference.partial.tmp").replace(HERE/pending)
                    print(f"{i}/{len(targets)} {q} {len(calls)}",flush=True)
    if before:
        save("token-plan.json.gz",schedules)
        save("input-seal.json",dict(files={f:digest((HERE/f).read_bytes()) for f in FILES},
            parent={f:digest((OLD/f).read_bytes()) for f in PARENT},model=hw["model_sha256"],server=hw["server_sha256"],seed=rt.SEED,cap=96))
        print("Physical input packets:",sum(len(p["prompts"]) for p in schedules.values()))
    else:
        save("decisions.json",combined)
        (HERE/pending).unlink(missing_ok=True)
        save("decision-seal.json",{n:digest((HERE/n).read_bytes()) for n in ("input-seal.json","decisions.json","hardware.json")})


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("phase",choices=["tokenize","generate"])
    launch(cli.parse_args().phase)
