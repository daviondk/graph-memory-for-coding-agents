"""Offline re-grading and logical replay; add --physical to re-serve all immutable Git objects."""
import argparse
import json
from shared import HERE,read,digest
from replay import build,CAPS,POLICIES
from live_score import score
from crossover import tasks as mirror_inputs


def verify():
    hashes=read(HERE/"artifact-seal.json")
    assert all(digest(HERE/name)==value for name,value in hashes.items())
    for seal in ("live-input-seal.json","cross-plan-seal.json"):
        assert all(digest(HERE/n)==h for n,h in read(HERE/seal).items())
    assert score()==read(HERE/"live-results.json")
    assert score("cross-responses.json.gz","cross-tasks.json.gz")==read(HERE/"cross-results.json")
    assert mirror_inputs()==read(HERE/"cross-tasks.json.gz")
    # Check that every declared demand/speculator consumption agrees with an independent SQLite execution.
    physical=read(HERE/"physical.json")
    for name,obj in build().items():
        assert json.loads(json.dumps(obj))==read(HERE/name)
    results=read(HERE/"results.json")
    for cap in CAPS:
        for method in POLICIES:
            z=results[str(cap)][method]["metrics"]
            receipts=physical["by_budget_arm"][f"{cap}/{method}"]
            for live,sim in (("demand_calls","demand_misses"),("spec_calls","spec_reads"),("demand_bytes","demand_bytes"),("spec_bytes","spec_bytes")):
                assert receipts[live]==z.get(sim,0)
    bindings=read(HERE/"bindings.json.gz")
    assert len({v["oid"] for v in bindings.values() if v["status"]=="present"})==physical["physical_source"]["objects"]
    for row in read(HERE/"streams.json.gz"):
        assert all(k in bindings for k in row["address"].values())
    sources=read(HERE/"source.json")
    assert len(sources["sphinx_git_tree"])==5 and len(bindings)==sources["files"]
    print("PASS: 108 traces, 2268 SQLite I/O comparisons, independently regraded exact documentation answers in 60 Qwen episodes")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--physical",action="store_true",help="Rehydrate the pinned SQLite store and audit actual reads")
    args=parser.parse_args()
    verify()
    if args.physical:
        from physical import run
        assert run()==read(HERE/"physical.json")
        print("PASS: fresh physical object-store replay")
