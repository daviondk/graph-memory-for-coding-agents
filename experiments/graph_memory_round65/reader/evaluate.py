"""Grade sealed local choices against BugsJS's official fix paths, with paired project inference."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import numpy as np

import reader as run

HERE=run.HERE
COMPARISONS=(("direct_history","direct"),("direct_history","native"),("direct_history","fixed_direct"),
             ("direct","fixed_direct"),("fixed_direct_history","fixed_direct"),("direct_history","fixed_direct_history"))


def pack(values):
    return {"mean":float(np.mean(values)) if values else None,"n":len(values)}


def describe(values):
    return {"min":float(min(values)),"median":float(np.median(values)),"max":float(max(values))} if values else {}


def analyze_choices(tasks,plans):
    """Descriptive decomposition after the primary readout, for full graph versus imports."""
    groups=defaultdict(list)
    for q,r in tasks.items():
        control=r["modes"]["direct"]
        graph=r["modes"]["direct_history"]
        old_set=plans["issues"][q]["modes"]["direct"]["paths"]
        new_set=plans["issues"][q]["modes"]["direct_history"]["paths"]
        state=(control["conditional_oracle"],graph["conditional_oracle"],control["hit"],graph["hit"])
        key="".join(map(str,state))
        groups[key].append(dict(q=q,previous=control["chosen"],current=graph["chosen"],
                                previous_choice_still_available=control["chosen"] in new_set,
                                current_choice_already_available=graph["chosen"] in old_set))
    return {"bits":["control_has_gold","graph_has_gold","control_hit","graph_hit"],"groups":groups}


def grade():
    seal=run.read(HERE/"seal.json")
    for source,file in (("packs","packs.json"),("answers","answers.jsonl"),("hardware","hardware.json")):
        assert run.digest((HERE/file).read_bytes())==seal[source]
    plans=run.read(HERE/"packs.json")
    assert plans["model"]==run.MODEL_SHA and plans["server"]==run.SERVER_SHA and plans["params"]==run.PARAMS
    ranks,obs,registry=run.sealed_inputs()
    physical=[json.loads(line) for line in (HERE/"answers.jsonl").read_bytes().splitlines()]
    assert [r["pack"] for r in physical]==plans["order"]
    answers={r["pack"]:r for r in physical}
    assert len(answers)==len(physical)==len(plans["packs"])==seal["unique"]
    assert seal["valid"]==sum(r["digit"] is not None for r in physical)
    # This is the first target source opened by the reader pipeline.
    labels=run.read(run.OLD/"article-labels.json.gz")["rows"]
    assert set(labels)==set(ranks)==set(plans["issues"]) and len(labels)==87
    tasks={}
    for q,g in sorted(labels.items()):
        g=set(g)
        r=plans["issues"][q]
        assert g and r["modes"]==run.choices(q,ranks[q])
        assert r["issue_sha256"]==registry["selected"][q]["description_sha256"]
        first=r["first_file"]
        modes={}
        for arm,card in r["modes"].items():
            key=card["pack"]
            a=answers[key]
            options=card["paths"]
            assert first not in options and len(options)==len(set(options))==5 and a["prompt_sha256"]==plans["packs"][key]["token_sha256"]
            chosen=options[a["digit"]-1] if a["digit"] else None
            support=len(g.intersection(options))
            hit=int(chosen in g)
            modes[arm]=dict(chosen=chosen,pack=key,choice_position=a["digit"],hit=hit,
                            conditional_oracle=int(support>0),n_available=support,
                            mechanical_first=int(card["first"] in g),random_choice=support/5,
                            gained_recall=hit/len(g),joint_recall=(hit+int(first in g))/len(g),
                            joint_hit=int(first in g or bool(hit)))
        tasks[q]=dict(project=r["project"],first_is_gold=first in g,n_gold=len(g),remaining_gold=len(g-{first}),modes=modes)
    return tasks,plans,physical


def aggregate(tasks,plans,physical):
    metrics={}
    for arm in run.ARMS:
        decisions=[v["modes"][arm] for v in tasks.values()]
        present=[x for x in decisions if x["conditional_oracle"]]
        eligible=[v["modes"][arm] for v in tasks.values() if v["remaining_gold"]>0]
        metrics[arm]=dict(n=len(decisions),hits=sum(x["hit"] for x in decisions),hit1=pack([x["hit"] for x in decisions]),
          mechanical_first=sum(x["mechanical_first"] for x in decisions),oracle_hits=len(present),
          misses_with_available=sum(not x["hit"] for x in present),missing_from_pack=len(decisions)-len(present),
          hits_if_eligible=sum(x["hit"] for x in eligible),eligible=len(eligible),
          hit_if_available=pack([x["hit"] for x in present]),mean_added_recall=pack([x["gained_recall"] for x in decisions]),
          joint_recall=pack([x["joint_recall"] for x in decisions]),joint_hit=pack([x["joint_hit"] for x in decisions]),
          random_uniform_mean=pack([x["random_choice"] for x in decisions]),
          selected_position_counts=dict(Counter(str(x["choice_position"]) for x in decisions)))
    projects=sorted({v["project"] for v in tasks.values()})
    assert len(projects)==10
    rng=np.random.default_rng(650329)
    sampled=rng.integers(len(projects),size=(10000,len(projects)))
    contrasts={}
    for treatment,control in COMPARISONS:
        by=defaultdict(list)
        counts=Counter()
        for v in tasks.values():
            t,c=[v["modes"][k] for k in (treatment,control)]
            delta=t["hit"]-c["hit"]
            by[v["project"]].append(delta)
            counts["wins" if delta>0 else "losses" if delta<0 else "ties"]+=1
            counts["pack_changed"]+=int(t["pack"]!=c["pack"])
            counts["choice_changed"]+=int(t["chosen"]!=c["chosen"])
            counts["oracle_gains"]+=int(t["conditional_oracle"]>c["conditional_oracle"])
            counts["oracle_losses"]+=int(t["conditional_oracle"]<c["conditional_oracle"])
        sums=np.array([sum(by[p]) for p in projects])
        sizes=np.array([len(by[p]) for p in projects])
        means=sums/sizes
        micro=sums[sampled].sum(axis=1)/sizes[sampled].sum(axis=1)
        macro=means[sampled].mean(axis=1)
        def interval(center,values):
            return dict(point=float(center),ci95=[float(x) for x in np.quantile(values,[.025,.975])])
        contrasts[treatment+"-"+control]=dict(counts=counts,micro=interval(sums.sum()/sizes.sum(),micro),
                     equal_project=interval(means.mean(),macro),projects={p:dict(n=len(by[p]),delta=sum(by[p])) for p in projects})
    cases=plans["issues"]
    corpus=dict(n=87,projects=len(projects),arm_packs=87*len(run.ARMS),
                unique_physical=len(physical),reuse=87*len(run.ARMS)-len(physical),
                valid_choices=sum(p["digit"] is not None for p in physical),
                changed_exposure=Counter(len({r["pack"] for r in case["modes"].values()}) for case in cases.values()),
                remaining_cases=sum(v["remaining_gold"]>0 for v in tasks.values()),
                first_file_relevant=sum(v["first_is_gold"] for v in tasks.values()),
                excerpts=Counter(x["excerpt_status"] for x in cases.values()),
                unique_input_tokens=describe([x["n_input"] for x in physical]),
                generated_tokens=sum(x.get("n_output",0) for x in physical),
                total_input_tokens=sum(x["n_input"] for x in physical),duration_s=sum(x.get("elapsed_s",0) for x in physical),
                per_call_duration=describe([x["elapsed_s"] for x in physical if "elapsed_s" in x]),
                elapsed_prompt_ms=sum(x.get("timings",{}).get("prompt_ms",0) for x in physical),
                elapsed_decode_ms=sum(x.get("timings",{}).get("predicted_ms",0) for x in physical),
                timeouts_or_transport=sum(len(x["transport_errors"]) for x in physical),
                valid_uncached=sum(x.get("timings",{}).get("cache_n")==0 for x in physical),
                common_issue_tokens=describe([x["issue_tokens"] for x in cases.values()]),
                common_source_tokens=describe([x["excerpt_tokens"] for x in cases.values()]),
                label_sha256=run.digest((run.OLD/"article-labels.json.gz").read_bytes()))
    return dict(corpus=corpus,metrics=metrics,paired=contrasts)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    tasks,plans,physical=grade()
    results=aggregate(tasks,plans,physical)
    for f,data in (("per_task.json",tasks),("results.json",results),("case-analysis.json",analyze_choices(tasks,plans))):
        if args.verify:
            assert run.read(HERE/f)==json.loads(json.dumps(data))
        else:
            run.save(HERE/f,data)
    print(results["corpus"]["unique_physical"],"Qwen completions for",len(tasks),"tasks",
          {m:(v["hits"],v["mechanical_first"],v["oracle_hits"]) for m,v in results["metrics"].items()})
