"""Pair predictions by displayed candidate path and evaluate against the sealed BugsJS targets."""
import argparse
from collections import Counter, defaultdict
import json
import numpy as np

from run import HERE, ORIGINAL, previous, validate


def read_run(folder):
    seal = previous.read(folder/"seal.json")
    for item, name in (("packs","packs.json"),("hardware","hardware.json"),("answers","answers.jsonl")):
        assert previous.digest((folder/name).read_bytes()) == seal[item]
    plan = previous.read(folder/"packs.json")
    answers = [json.loads(l) for l in (folder/"answers.jsonl").read_bytes().splitlines()]
    assert len(answers) == seal["unique"] == 166 and sum(a["digit"] is not None for a in answers) == seal["valid"]
    assert [a["pack"] for a in answers] == plan["order"]
    keyed = {a["pack"]:a for a in answers}
    assert set(keyed) == set(plan["packs"])
    for k, item in keyed.items():
        assert item["prompt_sha256"] == plan["packs"][k]["token_sha256"]
    return plan, keyed


def decision(pack, answers, gold):
    d = answers[pack["pack"]]["digit"]
    path = pack["paths"][d-1] if d is not None else None
    return dict(digit=d, path=path, hit=int(path in gold), oracle=int(bool(set(pack["paths"]) & gold)))


def paired_sample(data, projects, draws):
    grouped = defaultdict(list)
    for project, dx in data:
        grouped[project].append(dx)
    assert set(grouped)==set(projects)
    sums=np.array([sum(grouped[p]) for p in projects])
    sizes=np.array([len(grouped[p]) for p in projects])
    ratios=sums/sizes
    def interval(point, sample):
        return dict(point=float(point), ci95=np.quantile(sample,[.025,.975]).tolist())
    return dict(query=interval(sums.sum()/sizes.sum(),sums[draws].sum(axis=1)/sizes[draws].sum(axis=1)),
                project=interval(ratios.mean(),ratios[draws].mean(axis=1)),
                delta_counts=dict(sorted(Counter(int(d) for _,d in data).items())),
                by_project={p:dict(n=len(grouped[p]),total=sum(grouped[p])) for p in projects})


def analyze():
    current, rev_answers=read_run(HERE)
    original, old_answers=read_run(ORIGINAL)
    mapping=validate(original,current)
    assert mapping==current["original_to_reversed"] and current["order"]==[mapping[k] for k in original["order"]]
    old_device=previous.read(ORIGINAL/"hardware.json")
    curr_device=previous.read(HERE/"hardware.json")
    assert all(curr_device[k]==old_device[k] for k in ("model_sha256","server_sha256","server_args","runtime_pin"))
    labels=previous.read(previous.OLD/"article-labels.json.gz")["rows"]
    assert set(labels)==set(original["issues"])
    known=previous.read(ORIGINAL/"per_task.json")
    out={}
    unique={}
    for q, raw in sorted(labels.items()):
        g=set(raw)
        project=original["issues"][q]["project"]
        assert project==known[q]["project"] and g
        arms={}
        for arm in previous.ARMS:
            o=original["issues"][q]["modes"][arm]
            n=current["issues"][q]["modes"][arm]
            choices=[decision(pack,answers,g) for pack,answers in ((o,old_answers),(n,rev_answers))]
            old,new=choices
            k=known[q]["modes"][arm]
            assert (old["path"],old["hit"],old["oracle"])==(k["chosen"],k["hit"],k["conditional_oracle"])
            assert old["oracle"]==new["oracle"]
            arms[arm]=dict(original=old,reversed=new)
            assert unique.setdefault(o["pack"],choices)==choices
        out[q]=dict(project=project,arms=arms)
    assert len(unique)==166
    projects=sorted({r["project"] for r in out.values()})
    assert len(projects)==10
    draws=np.random.default_rng(650329).integers(len(projects),size=(10000,len(projects)))
    def stats(x):
        return paired_sample(x,projects,draws)
    def stability(pairs):
        return dict(n=len(pairs),same_path=sum(a["path"] is not None and a["path"]==b["path"] for a,b in pairs),
                    same_digit=sum(a["digit"] is not None and a["digit"]==b["digit"] for a,b in pairs),
                    invalid_pair=sum(a["digit"] is None or b["digit"] is None for a,b in pairs),
                    ground_truth_present=sum(a["oracle"] for a,b in pairs),
                    center_unchanged=sum(a["digit"]==b["digit"]==3 for a,b in pairs),
                    changes_with_gold=sum(a["oracle"] and a["path"]!=b["path"] for a,b in pairs),
                    changed_without_gold=sum(not a["oracle"] and a["path"]!=b["path"] for a,b in pairs),
                    wins=sum(a["hit"]<b["hit"] for a,b in pairs),losses=sum(a["hit"]>b["hit"] for a,b in pairs))
    results={}
    for arm in previous.ARMS:
        decisions=[i["arms"][arm] for i in out.values()]
        a=[(v["original"],v["reversed"]) for v in decisions]
        results[arm]={"original":sum(x["hit"] for x,_ in a),"reversed":sum(y["hit"] for _,y in a),
                      "oracle":sum(x["oracle"] for x,_ in a),"stability":stability(a)}
    pairs=(("direct_history","direct"),("direct_history","native"),("direct_history","fixed_direct"),
           ("fixed_direct_history","fixed_direct"))
    contrasts={}
    for a,b in pairs:
        by_order={}
        for order in ("original","reversed"):
            by_order[order]=[(r["project"],r["arms"][a][order]["hit"]-r["arms"][b][order]["hit"]) for r in out.values()]
        inter=[]
        for (project,reverse),(control,forward) in zip(by_order["reversed"],by_order["original"],strict=True):
            assert project == control
            inter.append((project,reverse-forward))
        contrasts[a+"-"+b]={k:stats(x) for k,x in by_order.items()}
        contrasts[a+"-"+b]["interaction"]=stats(inter)
    completion_counts={"generated_tokens":sum(item.get("n_output",0) for item in rev_answers.values())}
    inputs=[item["n_input"] for item in rev_answers.values()]
    completion_counts.update(unique=len(rev_answers),valid=sum(a["digit"] is not None for a in rev_answers.values()),
        input_tokens=sum(inputs),transport_errors=sum(len(a["transport_errors"]) for a in rev_answers.values()),
        wall_calls_s=round(sum(a.get("elapsed_s",0) for a in rev_answers.values()),6),
        cache_zero=sum(a.get("timings",{}).get("cache_n")==0 for a in rev_answers.values()))
    return out,dict(issues=len(out),projects=len(projects),modes=results,unique=stability(list(unique.values())),
                    provenance=completion_counts,contrasts=contrasts)


if __name__=="__main__":
    opts=argparse.ArgumentParser()
    opts.add_argument("--verify",action="store_true")
    args=opts.parse_args()
    outcomes,stats=analyze()
    for name,obj in (("per_task.json",outcomes),("results.json",stats)):
        if args.verify:
            assert previous.read(HERE/name)==json.loads(json.dumps(obj))
        else:
            previous.save(HERE/name,obj)
    print({k:(m["original"],m["reversed"]) for k,m in stats["modes"].items()},stats["unique"])
