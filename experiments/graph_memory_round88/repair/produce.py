"""Produce sealed, policy-blind equal-budget patch proposals on the local Qwen."""
import argparse
import os
from pathlib import Path
import sys

from intervention import ARMS,BASE,EXP,HERE,blind,choices,h,parent_scene,persist,read,slots_for
import generate as previous

FILES=("PROTOCOL_RU.md","produce.py","intervention.py","hardware.json","proposals.json.gz","calls.json.gz")


def prepare():
    assert not (HERE/"seal.json").exists(), "existing release; use --verify"
    sys.path.insert(0,str(EXP/"graph_memory_round64/solver"))
    import solve as local
    previous.HERE=HERE
    class NoLog:
        def __truediv__(self,key):
            assert key=="runtime.log"
            return Path(os.devnull)
    local.HERE=NoLog()
    past={r["id"]:r for r in read(BASE/"trajectories.json.gz")}
    records={}
    with local.local() as hw:
        engine=previous.Inference(local)
        if not (HERE/"hardware.json").exists():
            persist(HERE/"hardware.json",dict(**hw,python=sys.version,seed=previous.SEED,cache_prompt=False))
        for t in blind.TASKS:
            name=t["id"]
            raw,files,defs,evidence=parent_scene(t,past[name])
            chosen,ranks=choices(evidence)
            opening=evidence["anchor"]
            windows={}
            def view(key):
                if key not in windows:
                    d=defs[key]
                    used=0
                    lines=[]
                    for i in d["lines"]:
                        tokens=engine.tok(f"{i}|{files[d['path']][i-1]}\n")
                        if used+len(tokens)>780:
                            break
                        used+=len(tokens)
                        lines.append(i)
                    windows[key]=lines
                return windows[key]
            header="User-reported behavior: "+t["issue"]+"\nThree literal searches in order: "+", ".join(evidence["terms"])+"\nOriginal source windows:\n"
            arm_order=sorted(ARMS,key=lambda a:h(name+"|88|"+a))
            for arm in arm_order:
                sel=chosen[arm]
                second=sel["second"]
                view(opening); view(second)
                keys,slots=slots_for(name,second,opening,windows)
                parts=[header]
                for label,key in zip("AB",keys):
                    path,lines=slots[label]
                    parts.append(f"\n{label} {key}\n")
                    parts.extend(f"{i}|{files[path][i-1]}\n" for i in lines)
                key,reply=engine.call(name,"edit",parts,previous.EDIT_GRAMMAR,512)
                edits,status=blind.translate(reply,slots,raw)
                sel.update(prompt=key,windows=keys,edits=edits,status=status)
            records[name]=dict(evidence=evidence,ranks=ranks,arms=chosen,windows=windows,order=arm_order)
            print(name,len(engine.calls),len(set(r["second"] for r in chosen.values())),flush=True)
        calls=engine.calls
    persist(HERE/"calls.json.gz",calls)
    persist(HERE/"proposals.json.gz",records)
    persist(HERE/"seal.json",dict(files={f:h((HERE/f).read_bytes()) for f in FILES},
              inputs={p.relative_to(EXP).as_posix():h(p.read_bytes()) for p in (BASE/"seal.json",BASE/"tasks.json",
              EXP/"graph_memory_round87/ranking/results.json",EXP/"graph_memory_round86/adaptive_read/predict.py")},
              physical=len(calls),logical=sum(len(r["arms"]) for r in records.values())))
    journal=HERE/".calls.jsonl"
    if journal.exists():
        journal.unlink()
    verify(False)


def verify(check_source=False):
    seal=read(HERE/"seal.json")
    assert set(seal["files"])==set(FILES)
    assert all(h((HERE/f).read_bytes())==v for f,v in seal["files"].items())
    assert all(h((EXP/f).read_bytes())==v for f,v in seal["inputs"].items())
    calls=read(HERE/"calls.json.gz")
    rows=read(HERE/"proposals.json.gz")
    past={r["id"]:r for r in read(BASE/"trajectories.json.gz")}
    used=[]
    for t in blind.TASKS:
        name=t["id"]
        row=rows[name]
        ev=row["evidence"]
        assert ev["anchor"]==past[name]["opening"] and ev["terms"]==past[name]["terms"] and ev["file_groups"]==past[name]["groups"]
        if check_source:
            raw,files,defs,observed=parent_scene(t,past[name])
            assert observed==ev
        chosen,rankings=choices(ev)
        assert rankings==row["ranks"]
        assert row["order"]==sorted(ARMS,key=lambda a:h(name+"|88|"+a))
        for a,v in row["arms"].items():
            assert {k:v[k] for k in ("second","fallback")}==chosen[a]
            selected,slots=slots_for(name,v["second"],ev["anchor"],row["windows"])
            assert selected==v["windows"]
            call=calls[v["prompt"]]
            assert call["budget"]==2400 and call["cached"]==0 and 0<=call["generated"]<=512
            assert v["prompt"]==name+"|edit|"+call["prompt_sha"]
            if check_source:
                assert blind.translate(call["reply"],slots,raw)==(v["edits"],v["status"])
            used.append(v["prompt"])
        assert len({v["prompt"] for v in row["arms"].values()})==len({v["second"] for v in row["arms"].values()})
    assert len(used)==seal["logical"]==60 and set(used)==set(calls) and len(calls)==seal["physical"]
    print(len(rows),"tasks;",len(calls),"physical edits;",len(used),"logical edits")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect",action="store_true")
    mode.add_argument("--verify",action="store_true")
    mode.add_argument("--source",action="store_true")
    args=cli.parse_args()
    if not __debug__:
        cli.error("requires assertions")
    prepare() if args.collect else verify(args.source)
