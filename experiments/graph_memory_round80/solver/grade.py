"""Use the R79 pinned native judge and aggregate paired choices within a task first."""
from collections import Counter
from statistics import mean
from common import HERE, R79, h, load, save

ARMS = ("JOIN","LOG","BAG","mechanical")

def compute(traces, native):
    task_scores = {}
    for iid,row in traces.items():
        case = native[iid]
        outcomes = {name:case["runs"][digest] for name,digest in case["patches"].items()}
        arms = {}
        for arm in ARMS:
            choices = [p["mechanical"] if arm=="mechanical" else p["arms"][arm]["candidate"]
                       for p in row["predictions"]]
            picks = [outcomes[c] for c in choices]
            arms[arm] = dict(choices=choices,counts=dict(Counter(choices)), resolved=sum(p["resolved"] for p in picks),
                nonempty=sum(case["patches"][c]!=h("") for c in choices),
                f2p=sum(p["f2p"][0] for p in picks), f2p_total=sum(p["f2p"][1] for p in picks),
                p2p=sum(p["p2p"][0] for p in picks), p2p_total=sum(p["p2p"][1] for p in picks))
        opportunity = {}
        for name,val in outcomes.items():
            obs = row["observations"][name]["checks"]
            opportunity[name] = {k:val[k] for k in ("resolved","f2p","p2p")} | dict(
                patch_sha=case["patches"][name], public=sum(ok for _,ok in obs),public_total=len(obs))
        task_scores[iid] = dict(arms=arms,candidates=opportunity,
            distinct_native_resolutions=len({v["resolved"] for v in outcomes.values()}),
            distinct_native_f2p=len({v["f2p"][0] for v in outcomes.values()}))
    summary = {}
    for arm in ARMS:
        rows = [r["arms"][arm] for r in task_scores.values()]
        summary[arm] = dict(resolved=sum(x["resolved"] for x in rows),delivery_slots=sum(len(x["choices"]) for x in rows),
                           nonempty=sum(x["nonempty"] for x in rows),
                           task_mean_f2p=mean(x["f2p"]/x["f2p_total"] for x in rows),
                           task_mean_p2p=mean(x["p2p"]/x["p2p_total"] for x in rows))
    contrasts = {}
    for other in ("BAG","LOG"):
        differences = [(v["arms"]["JOIN"]["resolved"]-v["arms"][other]["resolved"])/6 for v in task_scores.values()]
        win=loss=same=0
        for iid, row in task_scores.items():
            for a,b in zip(row["arms"]["JOIN"]["choices"],row["arms"][other]["choices"]):
                aa,bb = (int(row["candidates"][k]["resolved"]) for k in (a,b))
                win += aa>bb
                loss += aa<bb
                same += aa==bb
        contrasts["JOIN-"+other] = dict(native_task_differences=differences,task_mean=mean(differences),
                                        paired_slots=dict(win=win,loss=loss,tie=same))
    return dict(tasks=task_scores,arms=summary,contrasts=contrasts,independent_tasks=len(traces))

def run():
    frozen = load("prediction-seal.json")
    assert all(h((HERE/f).read_bytes())==d for f,d in frozen.items())
    from importlib.util import module_from_spec,spec_from_file_location
    spec=spec_from_file_location("r79_native_transport",R79/"score.py")
    previous=module_from_spec(spec)
    spec.loader.exec_module(previous)
    traces=load("trajectories.json.gz")
    inputs={
        "decision-seal.json": frozen,
        "selection.json":{"tasks":{i:{"base":r["base"],"modules":r["modules"]} for i,r in traces.items()}},
        "decisions.json":{i:{k:{"patch":v["patch"]} for k,v in r["attempts"].items()} for i,r in traces.items()},
    }
    previous.HERE=HERE
    previous.ARMS=("first","second")
    previous.read=inputs.__getitem__
    previous.write=save
    previous.run()
    save("results.json",compute(traces,load("native-results.json")))

if __name__=="__main__":
    run()
