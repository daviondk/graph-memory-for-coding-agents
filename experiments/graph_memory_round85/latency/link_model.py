"""Post-hoc serialized-transfer scenario, recomputed from paired task latency and wire counts."""
import argparse
import json
from pathlib import Path
import numpy as np

from analyze import HERE,load,unpack
from schedule import SEED

A,B="PlusByte","UniformParts"


def derived(folder):
    catalog=load(folder/"catalog.json.gz")
    stream=unpack(catalog,load(folder/"measurements.json.gz"))
    panels={}
    for panel in sorted({v["panel"] for v in catalog.values()}):
        keys=sorted(k for k,v in catalog.items() if v["panel"]==panel and v["reads"])
        projects=sorted({catalog[k]["project"] for k in keys})
        ids=np.array([projects.index(catalog[k]["project"]) for k in keys])
        rng=np.random.default_rng(SEED)
        draws=rng.integers(len(projects),size=(10000,len(projects)))
        weight=np.bincount(ids)[draws].sum(axis=1)
        saved,added,extra_calls=[],[],[]
        tasks={}
        for k in keys:
            v=catalog[k]
            n=v["reads"]
            a,b=v["counts"][A],v["counts"][B]
            modeled=lambda c:16*c["sql"]+c["source_keys"]+c["blob_bytes"]
            gain=modeled(b)-modeled(a)
            repetitions=[(sum(r[A])-sum(r[B]))/(n*1000) for r in stream[k,"query"]]
            delta=float(np.median(repetitions))
            ncall=a["sql"]-b["sql"]
            saved.append(gain/n)
            added.append(delta)
            extra_calls.append(ncall/n)
            tasks[k]=dict(project=v["project"],reads=n,wire_bytes_saved=gain,additional_selects=ncall,
                          local_us_per_read=delta)
        def resample(arr):
            return np.bincount(ids,weights=arr)[draws].sum(axis=1)/weight
        gain_bs,delta_bs=resample(saved),resample(added)
        assert np.all(gain_bs>0) and np.all(delta_bs>0)
        ci=list(np.quantile(1e6*gain_bs/delta_bs,[.025,.975]))
        all_read_saving=sum(v["wire_bytes_saved"] for v in tasks.values())
        all_extra_us=sum(v["reads"]*v["local_us_per_read"] for v in tasks.values())
        panels[panel]=dict(tasks=tasks,saved_bytes_per_read=float(np.mean(saved)),
            extra_us_per_read=float(np.mean(added)),additional_calls_per_read=float(np.mean(extra_calls)),
            all_additional_selects=sum(v["additional_selects"] for v in tasks.values()),
            all_wire_bytes_saved=all_read_saving,all_extra_us=all_extra_us,
            equal_task_Bps=float(1e6*np.mean(saved)/np.mean(added)),joint_project_ci95_Bps=ci,
            pooled_Bps=1e6*all_read_saving/all_extra_us)
    return panels


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=HERE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res=derived(args.out)
    path=args.out/"link_model.json"
    if args.verify:
        assert res==load(path)
    else:
        with path.open("x",encoding="utf-8") as f:
            json.dump(res,f,sort_keys=True,separators=(",",":"))
            f.write("\n")
    for p,r in res.items():
        print(p,round(r["equal_task_Bps"]),[round(x) for x in r["joint_project_ci95_Bps"]],
              r["additional_calls_per_read"],r["all_wire_bytes_saved"],round(r["pooled_Bps"]))

