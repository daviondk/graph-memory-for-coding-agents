"""Grade generated bodies only after all responses have been locked; offline Docker execution."""
import argparse
import ast
from collections import Counter
import json
from math import comb
import re
from statistics import fmean

from design import HERE, R56, filehash, isolation, read, save, study
import grade


def sum_arms(rows):
    out={}
    for arm in ("base","graph"):
        group=[r[arm] for r in rows.values()]
        total=sum(v["oracle_examples"] for v in group)
        n=sum(v["passed_examples"] for v in group)
        out[arm]=dict(ok=sum(v["all_pass"] for v in group),n=len(group),oracle_examples=total,passed_examples=n,
                      pooled_examples=n/total if total else None,
                      mean_task_fraction=fmean(v["passed_examples"]/v["oracle_examples"] for v in group) if group else None,
                      statuses=dict(Counter(v["status"] for v in group)),inputs=sum(v["input_tokens"] for v in group),
                      outputs=sum(v["output_tokens"] for v in group))
    ds=[int(v["graph"]["all_pass"])-int(v["base"]["all_pass"]) for v in rows.values()]
    w,l,t=ds.count(1),ds.count(-1),ds.count(0)
    return dict(arms=out,win=w,loss=l,tie=t,delta=fmean(ds) if ds else None,
                sign_p=min(1.,2*sum(comb(w+l,i) for i in range(min(w,l)+1))/2**(w+l)))


def normalized_calls(text,name):
    calls=set()
    for match in re.finditer(r"\b"+re.escape(name)+r"\s*\(",text):
        tail=text[match.start():]
        for end in (j for j,c in enumerate(tail) if c==")"):
            try:
                expression=ast.parse(tail[:end+1],mode="eval").body
            except (SyntaxError,ValueError):
                continue
            if isinstance(expression,ast.Call) and isinstance(expression.func,ast.Name) and expression.func.id==name:
                calls.add(ast.dump(expression,annotate_fields=False,include_attributes=False))
                break
    return calls


def execute():
    answers=[json.loads(line) for line in (HERE/"generations.jsonl").read_bytes().splitlines()]
    selected=read(HERE/"selected.json.gz")
    jobs=[]
    marks={}
    for answer in answers:
        q,a=answer["q"],answer["arm"]
        task=selected[q]["task"]
        if "content" not in answer:
            marks[(q,a)]="transport_missing"
            continue
        code,status=grade.parse_answer(answer["content"],task["name"])
        marks[q,a]=status
        if code:
            jobs.append(dict(id=q+"|"+a, repo=task["repo"],path=task["path"],name=task["name"],kind="model",answer=code))
    return dict(runs=isolation.execute(jobs),marks={q+"|"+a:s for (q,a),s in marks.items()})


def analyze(execution):
    generation=read(HERE/"generation-seal.json")
    assert generation["answers"]==filehash(HERE/"generations.jsonl") and generation["plan"]==filehash(HERE/"generation-plan.json")
    selected=read(HERE/"selected.json.gz"); prompt=read(HERE/"prompts.json.gz")
    calibration=read(HERE/"calibration.json.gz")
    tests=read(study.RAW/"author-inputs.json")
    records={};responses={}
    for l in (HERE/"generations.jsonl").read_bytes().splitlines():
        v=json.loads(l)
        assert v["arm"] not in responses.setdefault(v["q"],{})
        responses[v["q"]][v["arm"]]=v
    for q,r in selected.items():
        name=r["task"]["name"]
        total=calibration[q+"|reference"]["run"]
        assert total>0 and calibration[q+"|reference"]["passed"]
        record=dict(changed=prompt[q]["arms"]["base"]["sha256"]!=prompt[q]["arms"]["graph"]["sha256"],
                    repo=r["task"]["repo"])
        gold=set().union(*(normalized_calls(e,name) for e in tests[q]["examples"]))
        for a in ("base","graph"):
            ans=responses[q][a]
            pp=prompt[q]["arms"][a]
            assert ans["prompt"]==pp["sha256"]
            k=q+"|"+a
            measured=execution["runs"].get(k,{})
            if measured.get("run")==total:
                good=total-measured["failed"]
                status="pass" if good==total else "failed_examples"
            else:
                good=0
                status="isolated_runtime_failure" if k in execution["runs"] else execution["marks"][k]
            old=normalized_calls(pp["visible"],name)
            record[a]=dict(all_pass=good==total,passed_examples=good,oracle_examples=total,status=status,
                           stop=ans.get("stop"),input_tokens=pp["n"],output_tokens=ans.get("generated_tokens",0),
                           visible_target_call_count=len(old),matched_current_call_count=len(old & gold),
                           oracle_direct_call_count=len(gold))
        if not record["changed"]:
            record["identical_generation"]=responses[q]["graph"].get("content")==responses[q]["base"].get("content")
        records[q]=record
    by_project={repo:sum_arms({q:r for q,r in records.items() if r["repo"]==repo}) for repo in study.SPECS}
    leave={repo:sum_arms({q:r for q,r in records.items() if r["repo"]!=repo})["delta"] for repo in study.SPECS}
    all_tasks=sum_arms(records)
    warnings_in_outputs={a:sum(r[a]["stop"]=="limit" for r in records.values()) for a in ("base","graph")}
    result=dict(overall=all_tasks,projects=by_project,
                changed=sum_arms({q:r for q,r in records.items() if r["changed"]}),
                identical=sum_arms({q:r for q,r in records.items() if not r["changed"]}),leave_one_project_out=leave,
                clipped=warnings_in_outputs,
                identical_generation_agreement=sum(r.get("identical_generation",False) for r in records.values()),
                overlap_tasks={a:sum(r[a]["matched_current_call_count"]>0 for r in records.values()) for a in ("base","graph")},
                missing=sum("content" not in res for both in responses.values() for res in both.values()),
                generation_calls=sum(map(len,responses.values())),
                comments="Direct-call overlap is AST equality of argument expressions in the actually visible excerpt versus available author doctest calls. It does not measure overlap in meaning.")
    return records,result


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--rerun",action="store_true")
    args=cli.parse_args()
    seal=read(HERE/"generation-seal.json")
    assert seal["answers"]==filehash(HERE/"generations.jsonl") and seal["plan"]==filehash(HERE/"generation-plan.json")
    if args.rerun or not args.verify:
        runs=execute()
        if args.verify:
            original=read(HERE/"execution.json.gz")
            assert original["marks"]==runs["marks"] and original["runs"].keys()==runs["runs"].keys()
            for k,initial in original["runs"].items():
                current=runs["runs"][k]
                if initial!=current:
                    # In this pinned doctest failure, repr(first) contains a changing process address.
                    assert k.rsplit("|",2)[-2]=="peek"
                    assert {v:w for v,w in initial.items() if v!="failure_digest"}=={v:w for v,w in current.items() if v!="failure_digest"}
        else:
            save("execution.json.gz",runs)
    records,result=analyze(read(HERE/"execution.json.gz"))
    for name,obj in (("per-task.json.gz",records),("results.json",result)):
        if args.verify:
            assert read(HERE/name)==obj
        else:
            save(name,obj)
    print(result["overall"])
