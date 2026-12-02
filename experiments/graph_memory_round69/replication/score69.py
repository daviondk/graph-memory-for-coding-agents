"""Score with the original sealed grader and transparently combine the two prespecified contrasts."""
import argparse
import ast
import json
import re
from collections import Counter
from urllib.request import urlopen
from common import HERE, OLD, MODES, design, digest, read, safe69, write
import grade69 as previous


def score():
    previous.HERE=HERE
    previous.read=read
    rows,result=previous.evaluate()
    keys=("contrastive/recent","contrastive/first_failure")
    ordered=sorted(keys,key=lambda k:result["contrasts"][k]["all"]["sign_p"])
    corrected={}
    high=0.
    for i,k in enumerate(ordered):
        high=max(high,min(1.,(len(keys)-i)*result["contrasts"][k]["all"]["sign_p"]))
        corrected[k]=high
    result["primary_two_holm"]={k:dict(**result["contrasts"][k]["all"],holm_p=corrected[k]) for k in keys}
    before=read("results.json",OLD)
    result["descriptive_all_72"]={m:result["totals"][m]["full"]+before["totals"][m]["full"]
                                   for m in ("original",*MODES)}
    return rows,result


def literal_calls_in_description(case):
    calls=set()
    for match in re.finditer(r"\b"+re.escape(case["entry"])+r"\s*\(",case["description"]):
        for end in range(match.end(),len(case["description"])):
            if case["description"][end]!=")":
                continue
            try:
                expr=ast.parse(case["description"][match.start():end+1],mode="eval").body
                calls.add(repr(tuple(ast.literal_eval(a) for a in expr.args)))
            except (ValueError,SyntaxError,AttributeError):
                continue
            break
    return calls


def verify_population():
    initial=read("roster.json",OLD)
    panel=read("panel.json.gz")
    roster=read("roster.json")
    plan=read("token-plan.json.gz")
    decisions=read("decisions.json")
    outcome=read("case-results.json.gz")
    identifiers={r["id"] for r in panel}
    assert sorted(identifiers)==sorted(set(initial["eligible"])-set(initial["selected"]))
    assert len(identifiers)==len(panel)==len(outcome)==len(plan)==len(decisions)==56
    physical=[]
    differences=Counter()
    for c in panel:
        q=c["id"]
        e=c["observations"]
        failing=[i for i in range(len(e)) if not e[i]["match"]]
        pass_lines={ln for o in e if o["match"] for ln in o["lines"]}
        choice=max(failing,key=lambda i:(len(set(e[i]["lines"])-pass_lines),len(set(e[i]["lines"])),-i))
        assert c["selected"]["contrastive"]==[choice] and c["selected"]["first_failure"]==[failing[0]]
        for k in ("recent","first_failure"):
            differences[k]+=c["selected"][k]!=[choice]
        p,d=plan[q],decisions[q]
        assert len({len(v) for v in p["prompts"].values()})==1
        assert p["assignment"] == d["assignment"]
        assert set(d["calls"])==set(p["prompts"])
        for key,call in d["calls"].items():
            seq=p["prompts"][key]
            assert key==call["token_sha"] and call["n_input"]==len(seq) and call["n_output"]<=96
            physical.append(call)
    return dict(disjoint_ids=len(identifiers),known_initial_ids=len(initial["selected"]),
                physical_calls=len(physical),logical_calls=len(panel)*5,
                distinct_contrastive=dict(differences),minimum_input=min(x["n_input"] for x in physical),
                maximum_input=max(x["n_input"] for x in physical),observed_transport_issues=sum(bool(x["transport_errors"]) for x in physical))


def independent_execution():
    panel=read("panel.json.gz")
    raw=urlopen(design.URL,timeout=30).read()
    assert digest(raw)==read("roster.json")["raw_sha256"]
    suites={r["task_id"]:r["test"] for r in map(json.loads,raw.splitlines())}
    outputs=read("decisions.json")
    previous_rows={r["id"]:r for r in read("case-results.json.gz")}
    totals, failures, novel_overlap=Counter(), [], []
    repeated,logical,suites_excluded=0,0,[]
    statuses=Counter()
    for c in panel:
        q=c["id"]
        suite=suites[q]
        handled=previous_rows[q]
        # Independent whole-program runner keeps the official trailing check(fn) in place.
        tree=ast.parse(suite)
        final=tree.body[-1]
        assert isinstance(final,ast.Expr) and isinstance(final.value,ast.Call)
        assert final.value.func.id=="check" and final.value.args[0].id==c["entry"]
        extra_args={v["args"] for v in safe69.literals(suite)[0]}-{v["args"] for v in c["observations"]}
        for args in sorted(extra_args&literal_calls_in_description(c)):
            novel_overlap.append([q,args])
        if handled["unscorable"]:
            suites_excluded.append(q)
            continue
        candidates={"original":c["source"]}
        for mode,slot in outputs[q]["assignment"].items():
            text=outputs[q]["calls"][slot["call"]]["text"].strip()
            m=re.fullmatch(r"([0-9]+)\|([^\n]+)",text)
            candidate=None
            if m:
                ls=c["source"].splitlines()
                idx=int(m[1])-1
                fn=next(v for v in ast.parse(c["source"]).body if isinstance(v,ast.FunctionDef) and v.name==c["entry"])
                code=m[2].strip()
                if 0<=idx<len(ls) and fn.lineno<idx+1<=fn.end_lineno and ls[idx].strip() and not ls[idx].lstrip().startswith("#") and code and ";" not in code and "__" not in code and not code.endswith("\\"):
                    ls[idx]=re.match(r"\s*",ls[idx])[0]+code
                    update="\n".join(ls)+"\n"
                    if safe69.validate(update):
                        candidate=update
            expected=handled["by_mode"][mode]["source_sha"]
            assert (digest(candidate) if candidate is not None else None)==expected,(q,mode)
            candidates[mode]=candidate
        checked={}
        for candidate in set(candidates.values()):
            if candidate is None:
                checked[None]=False
                continue
            import textwrap
            script="def verbatim_suite():\n"+textwrap.indent(candidate+"\n"+suite+"\nreturn True\n","    ")
            result=safe69.sandbox(dict(source=script,entry="verbatim_suite",cases=[dict(args="()",expect="True",truth=False)]))
            status=result["status"]
            if status=="ok":
                observation=result["observations"][0]
                status=observation["kind"]
                checked[candidate]=observation["match"]
            else:
                assert status in ("worker_budget","worker_failure"),(q,status)
                checked[candidate]=False
            statuses[status]+=1
            repeated+=1
        for mode,candidate in candidates.items():
            logical+=1
            passed=checked[candidate]
            totals[mode]+=passed
            if passed!=handled["by_mode"][mode]["full"]:
                failures.append([q,mode])
    assert not failures,failures
    return dict(**verify_population(),unique_valid_program_reexecutions=repeated,
                original_suite_outcomes_checked=logical,suites_excluded=suites_excluded,
                differences=failures,interpreter_statuses=dict(statuses),full_passes=dict(totals),
                additional_literal_checks_also_in_common_description=novel_overlap)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--audit",action="store_true")
    cli.add_argument("--verify",action="store_true")
    opts=cli.parse_args()
    if opts.audit:
        a=independent_execution()
        if opts.verify:
            assert a==read("audit.json")
        else:
            write("audit.json",a)
        print(a)
    else:
        entries,r=score()
        if opts.verify:
            assert entries==read("case-results.json.gz") and r==read("results.json")
        else:
            write("case-results.json.gz",entries)
            write("results.json",r)
        print({k:r[k] for k in ("n","primary_two_holm","official_unscorable","totals","descriptive_all_72")})
