"""Audit all pinned spring metadata; project the preselected next Cursor execution."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R85 = HERE.parents[1] / "graph_memory_round85"
sys.path.insert(0, str(R85 / "transfer"))
import archive85 as archive
import prepare_transfer as source
from transfer_io import anon, read, require, slug


def save(name, value, verify):
    path = HERE / name
    serialized = (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    if verify:
        require(json.loads(serialized) == read(path), f"mismatch: {name}")
        return
    with path.open("xb") as f:
        f.write(gzip.compress(serialized, mtime=0) if name.endswith(".gz") else serialized)


def roster():
    catalog = read(R85 / "hybrid/catalog.json.gz")["selected"]
    bank = read(R85 / "hybrid/inputs.json.gz")
    accepted = []
    for run in (2, 3):
        accepted.append({(v["task"], v["project"]) for sid, v in catalog.items()
                         if v["run"] == run and not v["prior_project"] and sid in bank})
    require(len(accepted[0]) == len(accepted[1]) == len(accepted[0] & accepted[1]) == 99,
            "common R85 spring roster")
    return accepted[0] & accepted[1], set(catalog)


def metadata(verify):
    allowed, used_ids = roster()
    old = read(R85 / "transfer/catalog.json.gz")
    used_ids.update(old["selected"])
    files = archive.files(source.SPRING)
    require([list(row) for row in files] == old["spring"], "source revision file identity")
    rows = archive.catalog(files, archive.META)
    runs = Counter()
    shards = []
    for spec, part in zip(files, rows):
        counts = Counter(r["run_index"] for r in part if r["scaffold"] == "cursor" and r["model"] == "composer-2.5")
        runs.update(counts)
        shards.append({"path": spec[0], "lfs_sha256": spec[2], "rows": len(part), "cursor_runs": dict(counts)})
    candidates = sorted(i for i in runs if i > 3)
    run = candidates[0] if candidates else None
    availability = dict(revision=archive.REV, panel=source.SPRING, author_rows=sum(map(len, rows)),
                        cursor_runs=dict(runs), next_run=run, shards=shards, roster=len(allowed))
    selected = {}
    if run is not None:
        for i, part in enumerate(rows):
            for j, r in enumerate(part):
                if (r["scaffold"], r["model"], r["run_index"]) != ("cursor", "composer-2.5", run):
                    continue
                task = anon("task", r["instance_id"])
                project = anon("project", slug(r["repo"]))
                if (task, project) not in allowed:
                    continue
                sid = anon("trace", r["trajectory_id"])
                require(sid not in selected and sid not in used_ids, "repeated trajectory identifier")
                selected[sid] = dict(shard=i, row=j, repo=r["repo"], task=task, project=project,
                                     run=run, prior_project=False)
        require(len(selected) == len({v["task"] for v in selected.values()}), "duplicate task")
        availability["eligible_before_projection"] = len(selected)
        availability["missing_eligible_tasks"] = sorted(set(t for t,p in allowed) - {v["task"] for v in selected.values()})
        save("catalog.json.gz", dict(revision=archive.REV, spring=files, runs=[run], selected=selected), verify)
    save("availability.json", availability, verify)
    print("author rows", availability["author_rows"], "Cursor runs", sorted(runs.items()),
          "next", run, "eligible", len(selected), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("catalog", "inputs"))
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    require(__debug__, "run without -O")
    if args.stage == "catalog":
        metadata(args.verify)
    else:
        availability = read(HERE / "availability.json")
        require(availability["next_run"] is not None, "no qualifying published execution")
        source.HERE = HERE
        source.save = save
        source.prepare(args.verify)


if __name__ == "__main__":
    main()
