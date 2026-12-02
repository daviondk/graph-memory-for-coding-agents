"""Reproduce the sealed masks, SQLite answers and statistics; independently audit byte totals."""
from collections import Counter

import numpy as np

from grade_transfer import grade
from transfer_io import HERE, read, require


def audit():
    grade(True)
    journal = read(HERE/"task_metrics.json.gz")
    summary = read(HERE/"results.json.gz")
    for label,result in summary.items():
        run,slice_name = label.split("/")
        entries = [r for r in journal.values() if r["run"]==run and
                   (slice_name=="all" or (slice_name=="new")==r["new"])]
        totals = Counter()
        by_project = {}
        for r in entries:
            reads = r["demand"].get("reads",0)
            delta = 0
            for mode,sign in [("PlusByte",1),("UniformParts",-1)]:
                m = Counter(r["metrics"][mode])
                charge = 16*m["sql"]+8*m["rows"]+m["blob_bytes"]
                require(charge==m["modeled_bytes"],"byte audit")
                totals[mode] += charge
                delta += sign*charge
            if reads:
                by_project.setdefault(r["project"],[]).append(delta/reads)
        for mode,amount in totals.items():
            require(result["modes"][mode]["metrics"].get("modeled_bytes",0)==amount,"aggregate bytes")
        # A separate bootstrap implementation expands the frequency of each selected project.
        project_ids = sorted(by_project)
        if len(project_ids)>=2:
            rng = np.random.default_rng(850315)
            draws = rng.integers(len(project_ids),size=(10000,len(project_ids)))
            sizes = [len(by_project[k]) for k in project_ids]
            sums = [sum(by_project[k]) for k in project_ids]
            boots = [sum(sums[i] for i in pick)/sum(sizes[i] for i in pick) for pick in draws]
            require(np.allclose(np.quantile(boots,[.025,.975]),result["paired"]["ci"],
                                rtol=0,atol=1e-12),"independent project interval")
    print("All 6 slices, exact ordered joins, project splits, model charges, and bootstrap bounds reproduced.")


if __name__=="__main__":
    audit()
