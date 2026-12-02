"""Replay the released random-sum check with an explicit reproducible integer tape."""
import argparse
import ast
import json
import random
from urllib.request import urlopen
from common71 import digest, old, read, safe69, save, verify
from grade69 import patch

SUITE="ada47ce82c21301ead7324b08128c0797b82b5b76394ec8145534c86fd7e825f"


def evaluate():
    verify("decision-seal.json")
    rows=read("case-results.json.gz")
    q="Python/53"
    assert read("results.json")["reference_fails"]==[q]
    buf=urlopen(old.URL,timeout=30).read()
    assert digest(buf)==read("roster.json")["raw_sha256"]
    row=next(v for v in map(json.loads,buf.splitlines()) if v["task_id"]==q)
    template=row["test"]
    assert digest(template)==SUITE
    tree=ast.parse(template)
    function=tree.body[0]
    assert len(function.body)==7 and isinstance(function.body[0],ast.Import)
    assert ast.unparse(function.body[0])=="import random"
    loop=function.body[-1]
    assert ast.unparse(loop.iter)=="range(100)"
    assert ast.unparse(loop.body[0])=="x, y = (random.randint(0, 1000), random.randint(0, 1000))"
    rng=random.Random(710317)
    tape=[(rng.randint(0,1000),rng.randint(0,1000)) for _ in range(100)]
    function.body[0]=ast.parse("inputs = "+repr(tape)).body[0]
    loop.body[0].value=ast.parse("inputs[i]",mode="eval").body
    fixed=ast.unparse(tree)
    case=next(x for x in read("panel.json.gz") if x["id"]==q)
    calls=read("calls.json.gz")[q]
    src={k:patch(case,v["text"])[0] for k,v in calls.items()}
    src["reference"]=(row["declaration"].rstrip()+"\n"+row["canonical_solution"].rstrip()+"\n").lstrip("\n")
    src["original"]=case["source"]
    assert src["A"]==src["B"]==src["reference"]
    outcomes={s:safe69.sandbox(dict(source=s,entry=case["entry"],suite=fixed)) for s in set(src.values())}
    ok={k:outcomes[s].get("passed",False) for k,s in src.items()}
    assert ok==dict(A=True,B=True,reference=True,original=False)
    totals={k:sum(item["success"][k] for item in rows)+int(k!="original") for k in rows[0]["success"]}
    return dict(id=q,unmodified_suite_sha256=SUITE,fixed_tape_suite_sha256=digest(fixed),
                seed=710317,draw_pairs=100,unmodified_assert_statements=6,local_sensitivity=ok,adjusted_totals=totals)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args(); result=evaluate()
    if args.verify: assert result==read("calibration.json")
    else: save("calibration.json",result)
    print(result["adjusted_totals"])
