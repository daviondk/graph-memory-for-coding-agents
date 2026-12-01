"""Independent checks for catalog access, file decisions, equal budgets and author-test counts."""
from collections import Counter
import json
from math import comb
from cohort import HERE,MODES,h,read,save

def audit():
    roster=read(HERE/"roster.json")
    observations=read(HERE/"observations.json")
    calls=read(HERE/"calls.json")
    result=read(HERE/"results.json")
    changes={(r["id"],r["mode"]):r for r in map(json.loads,(HERE/"changes.jsonl").read_bytes().splitlines())}
    stats={m:Counter() for m in MODES}
    costs={m:Counter() for m in MODES}
    pair=Counter()
    receipts=Counter()
    baseline=Counter()
    same_choice=0
    by_task={}
    pick_keys=set();fix_keys=set()
    for q in roster["tasks"]:
        name=q["id"]
        target=f"python_programs/{name}.py"
        saved=observations[name]
        r=result["tasks"][name]
        assert [x["path"] for x in saved]==q["previous"] and len(saved)==8
        receipts.update(records=len(saved),input_bytes=sum(x["bytes"] for x in saved),target_observed=int(target in q["previous"]))
        eps=r["baseline"]
        expected=q["n"]-len(q["public"])
        assert eps["total"]==expected
        baseline["whole_suites_passed"]+=eps["pass_all"]
        baseline["timed_out"]+=eps["limit"]=="timeout"
        baseline["collection_errors"]+=eps["errors"]>0
        baseline["parameters"]+=expected
        candidate={}
        widths=set()
        for m in MODES:
            prediction=changes[name,m];raw=calls[prediction["choice_call"]]
            pick_keys.add(prediction["choice_call"]);widths.add(raw["n_input"])
            y=prediction["chosen"];candidate[m]=y
            score=r["variants"][m]
            assert y==score["chosen"] and score["location"]==(target==y)
            if raw["text"].isdigit(): assert y==roster["candidates"][int(raw["text"])-1]
            assert set(prediction["shown"])<=set(q["previous"])
            tests=score["tests"]
            assert tests["total"]==expected
            passed=(tests["exit"]==0 and tests["passed"]==expected and tests["errors"]==tests["skipped"]==tests["failed"]==0 and tests["limit"] is None)
            assert tests["pass_all"]==passed
            red_green=bool(score["edit"]=="applied" and not eps["pass_all"] and passed)
            assert score["solved"]==red_green
            stats[m].update(location=int(y==target),solved=int(red_green),applied=int(score["edit"]=="applied"),
                            target_shown=int(target in prediction["shown"]),tests_passed=int(passed))
            costs[m].update(choice_tokens=raw["n_input"],source_read_bytes=prediction["source_bytes"])
            if prediction["edit_call"]:
                fix_keys.add(prediction["edit_call"])
                costs[m]["patch_tokens"]+=calls[prediction["edit_call"]]["n_input"]
        outputs=r["variants"]
        d=int(outputs["linked"]["solved"])-int(outputs["recent"]["solved"])
        pair[d]+=1
        if candidate["linked"]==candidate["recent"]:
            assert changes[name,"linked"]["edit_call"]==changes[name,"recent"]["edit_call"] and outputs["linked"]["tests"]==outputs["recent"]["tests"]
            same_choice+=1
        assert len(widths)==1
        by_task[name]={"choices_equal":len(set(candidate.values()))==1,"main_delta":d,
                       "warmup_contains_target":target in q["previous"],"hidden":expected}
    wins,losses=pair[1],pair[-1]
    n=wins+losses
    p=min(1.,2*sum(comb(n,k) for k in range(min(wins,losses)+1))/2**n) if n else 1.
    assert pick_keys|fix_keys==set(calls) and not pick_keys&fix_keys
    assert {k:v["solved"] for k,v in stats.items()}=={k:v["solved"] for k,v in result["summary"].items()}
    completed=dict(physical_calls=len(calls),choice_calls=len(pick_keys),edit_calls=len(fix_keys),
                   input_tokens=sum(v["n_input"] for v in calls.values()),output_tokens=sum(v["n_output"] for v in calls.values()),
                   transport_errors=sum(len(v["transport_errors"]) for v in calls.values()),
                   summed_call_seconds=round(sum(v["elapsed_s"] or 0 for v in calls.values()),6))
    return dict(n=len(roster["tasks"]),physical=completed,per_mode=stats,logical_cost=costs,
                previous_observations=receipts,baseline=baseline,same_choice_linked_recent=same_choice,
                primary=dict(wins=wins,losses=losses,ties=pair[0],exact_pair_sign_p=p),cases=by_task)

if __name__=="__main__":
    out=audit(); save(HERE/"audit.json",out)
    print(out["per_mode"],out["primary"],out["physical"])
