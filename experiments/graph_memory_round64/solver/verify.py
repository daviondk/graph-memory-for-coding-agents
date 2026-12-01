"""Independent checks for sample membership, prompt equality, separation and executable outcomes."""
import argparse
import ast
from collections import Counter
import json
from hashlib import sha256
import struct
import zipfile

from design import HERE, PRIOR, R56, filehash, read, save, study

def verify():
    selected=read(HERE/"selected.json.gz")
    order=read(HERE/"generation-plan.json")["order"]
    plan=read(HERE/"prompts.json.gz")
    graded=read(HERE/"per-task.json.gz")
    result=read(HERE/"results.json")
    executions=read(HERE/"execution.json.gz")
    calibration=read(HERE/"calibration.json.gz")
    pins=read(R56/"pins.json")
    old=set().union(*(read(p).keys() for p in (R56/"selections.json.gz",R56/"extra-selections.json.gz",PRIOR)))
    assert not old.intersection(selected)
    assert set(plan)==set(selected)==set(graded)
    answers=[json.loads(line) for line in (HERE/"generations.jsonl").read_bytes().splitlines()]
    assert [(a["q"],a["arm"]) for a in answers]==[tuple(x) for x in order]
    assert len(answers)==2*len(selected) and len({(a["q"],a["arm"]) for a in answers})==len(answers)
    assert filehash(HERE/"generations.jsonl")==read(HERE/"generation-seal.json")["answers"]
    pidx={(a["q"],a["arm"]):a for a in answers}
    tallies=Counter()
    for repo in study.SPECS:
        path=study.RAW/(repo.replace("/","__")+".zip")
        assert filehash(path)==pins[repo]["package_sha"]
        with zipfile.ZipFile(path) as package:
            for q,row in selected.items():
                target=row["task"]
                if target["repo"]!=repo:
                    continue
                functions=ast.parse(package.read(target["path"])).body
                src=next(f for f in functions if isinstance(f,ast.FunctionDef) and f.name==target["name"])
                desc=ast.get_docstring(src).split(">>>",1)[0].strip()[:1300]
                assert target["question"].split(":\n",1)[1]==desc and ">>>" not in target["question"]
                assert all(score["sha"]!=pins[repo]["head"] for score in row["arms"].values())
                arms=plan[q]["arms"]
                assert arms["base"]["n"]==arms["graph"]["n"] and arms["base"]["evidence_tokens"]==arms["graph"]["evidence_tokens"]
                for a,p in arms.items():
                    ans=pidx[q,a]
                    assert sha256(struct.pack(f"<{len(p['tokens'])}I",*p["tokens"])).hexdigest()==p["sha256"]==ans["prompt"]
                    assert ans["input_tokens"]==len(p["tokens"])
                    tallies["completed"]+=int("content" in ans)
                    if "content" in ans:
                        tallies["full_prompt_recomputed"]+=int(ans["timings"]["prompt_n"]==len(p["tokens"]))
                        tallies["eos"]+=int(ans["stop"]=="eos")
                        assert ans["generated_tokens"]<=512
                    item=executions["runs"].get(q+"|"+a,{})
                    total=calibration[q+"|reference"]["run"]
                    good=(total-item["failed"]) if item.get("run")==total else 0
                    assert (total,good,good==total)==(graded[q][a]["oracle_examples"],graded[q][a]["passed_examples"],graded[q][a]["all_pass"])
                    tallies[a+"_pass"]+=good==total
                    tallies[a+"_good"]+=good
                    tallies[a+"_cases"]+=total
                tally_name="different" if arms["base"]["tokens"]!=arms["graph"]["tokens"] else "identical"
                tallies[tally_name]+=1
    for a in ("base","graph"):
        panel=result["overall"]["arms"][a]
        assert [tallies[a+suffix] for suffix in ("_pass","_good","_cases")]==[panel[k] for k in ("ok","passed_examples","oracle_examples")]
    return dict(cases=len(selected),prior_solver_selected_overlap=0,pairs_verified=len(selected),measurements=dict(tallies))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    checks=verify()
    if args.verify:
        assert read(HERE/"audit.json")==checks
    else:
        save("audit.json",checks)
    print(checks)
