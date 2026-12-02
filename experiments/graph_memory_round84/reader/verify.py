"""Verify the frozen GPU receipts and grades. Optional input checks make zero completion calls."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from statistics import mean

from generate import prepare
from projection import DATA,EXP,HERE,PARENT,project,read,safe_rows,store


def independent():
    chosen=read("selection.json.gz")
    pred=read("predictions.json.gz")
    calls=read("calls.json.gz")
    plan=read("inputs.json.gz")
    out=read("results.json")
    labels=read(PARENT/"labels.json.gz")
    scores=read("scores.json.gz")
    assert len(chosen)==len(pred)==len(scores)==96 and len(calls)==len(plan["plans"])==288
    for p,r,s in zip(pred,chosen,scores,strict=True):
        assert p["row"]==r["id"]==s["row"]
        assert p["anchor"]==r["ids"][0] and p["reserve"]==r["ids"][1:]
        pr=p["reserve"]
        f=plan["features"][str(p["row"])]
        assert all(0<=a["n"]<=208 for a in f["excerpts"]) and len(f["excerpts"])==4
        dense=f["query_weights"]
        covered, *groups=f["visible_terms"]
        lexical=[2*sum(dense[i] for i in g)-sum(dense[i] for i in set(g)&set(covered)) for g in groups]
        assert lexical==p["lex_scores"]
        for arm in p["choices"]:
            picks=[]
            for j in (0,1):
                key=f"{r['id']}/{arm}/{j}"
                receipt=calls[key]
                if receipt["choice"] is None:
                    picks.append(None)
                else:
                    assert receipt["cached"]==0 and receipt["evaluated"]==plan["budget"]
                    assert 1<=receipt["generated"]<=4 and receipt["token_sha"]==plan["plans"][key]["token_sha"]
                    order=r["order"][::1 if j==0 else -1]
                    picks.append(order[ord(receipt["choice"])-ord("A")])
            assert picks==p["choices"][arm]
            assert p["second"][arm]==(picks[0] if picks[0] is not None and picks[0]==picks[1] else pr[0])
        lab=labels[r["id"]]
        for arm,second in s["chosen"].items():
            assert second in pr
            if arm!="PoolOracle":
                assert p["second"][arm]==second
            gold=lab["declared"]
            assert s["hits"][arm]==sum(g==p["anchor"] or g==second for g in gold)
    for panel,records in (("all96",scores),("ablation48",scores[:48])):
        for m,v in out[panel]["methods"].items():
            n=len(records)
            assert v["all"]==sum(s["hits"][m]==s["needed"] for s in records)
            assert v["any"]==sum(s["hits"][m]>0 for s in records)
            assert v["mean_fraction"]==mean(s["hits"][m]/s["needed"] for s in records)
    print("Independently checked 96 constrained two-session slates, both orders and the 48 paired controls.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--upstream",action="store_true",help="re-extract the original word windows on CPU")
    cli.add_argument("--tokens",action="store_true",help="rehash token arrays with the pinned local tokenizer, without completions")
    cli.add_argument("--data",type=Path,default=DATA)
    args=cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    for name in ("generate.py","grade.py"):
        subprocess.run([sys.executable,"-B",str(HERE/name),"--verify"],check=True)
    independent()
    if args.upstream or args.tokens:
        rows=project(args.data)
        store("selection.json.gz",safe_rows(rows),True)
        print("Reproduced 384 dated excerpt digests from original data.")
        if args.tokens:
            sys.path.insert(0,str(EXP/"graph_memory_round64/solver"))
            import solve as local
            class NoLog:
                def __truediv__(self,name):
                    assert name=="runtime.log"
                    return Path(os.devnull)
            local.HERE=NoLog()
            with local.local():
                _,safe=prepare(local,rows)
                store("inputs.json.gz",safe,True)
            print("Reproduced every model input hash with no completions; private server closed.")

