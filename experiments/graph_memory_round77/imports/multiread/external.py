"""Pin the independent sample by earlier metadata and acquire its exact Git revision fixtures."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from collect import checkout_job, trace_job
from shared import EXP, VER, anon, read, roster, save, task
import polars as pl
OLD = EXP / "graph_memory_round73/online"
REPOS = {"pytest-dev/pytest", "pylint-dev/pylint", "pydata/xarray"}
EXCLUDED = {"pytest-dev__pytest-5809", "pylint-dev__pylint-6903"}


def selected():
    picked = [r for r in read(OLD/"roster.json.gz")["rows"] if r["repo"] in REPOS and r["id"] not in EXCLUDED]
    original = {r["id"] for rows in roster().values() for r in rows}
    assert len({r["id"] for r in picked}) == len(picked) == 14 and all(r["id"] not in original for r in picked)
    return picked


def main():
    rows = selected()
    sources = {r["id"]:r for r in read(OLD/"trees.json.gz")}
    commits = dict(pl.read_parquet(VER, columns=["instance_id","base_commit"]).iter_rows())
    inputs = [("moatless",r,sources[r["id"]]["raw_sha256"]) for r in rows]
    aliases, jobs = {}, []
    with ThreadPoolExecutor(max_workers=5) as pool:
        for r, (_,q,names,opens,status) in zip(rows,pool.map(trace_job,inputs)):
            assert q == r["id"]
            hashes=[anon(p) for p in names]
            assert len(hashes)==len(set(hashes))
            aliases[task(q)] = dict(alias=hashes, python_reads=sorted(anon(p) for p in opens),trace_status=status,
                                    trace_sha256=sources[q]["raw_sha256"],commit=commits[q])
            jobs.append((q,r["repo"],commits[q],opens))
    access, trees = {}, {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for q, data, status in pool.map(checkout_job,jobs):
            access[task(q)] = status
            trees[task(q)] = data
    save(HERE/"external-aliases.json.gz",aliases)
    save(HERE/"external-neighbours.json.gz",trees)
    save(HERE/"external-access.json",access)
    print("traces",Counter(x["trace_status"] for x in aliases.values()),"snapshots",Counter(x["status"] for x in access.values()))


if __name__=="__main__":
    main()
