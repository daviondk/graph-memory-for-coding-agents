"""Descriptive post-freeze grading of every deletion against unchanged official target files."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def evaluate():
    gold = {row["id"]: set(row["gold"]) for row in read(
        HERE.parents[1] / "graph_memory_round74/official/observed.json.gz")}
    snapshots = {r["id"]: r for r in read(HERE / "snapshots.json.gz")}
    results = read(HERE / "predictions.json.gz")
    hit = {}
    changed = {}
    examples = []
    for row in results["rows"]:
        iid = row["id"]
        scene = snapshots[iid]
        paths = scene["paths"]
        counts = Counter()
        observed = gold[iid]
        for number, views, truncated in row["worlds"]:
            for mode, baseline, after in zip(("frequency", "text", "mixed"), row["base"], views):
                for k in (1, 3):
                    before_hit = any(paths[i] in observed for i in baseline[:k])
                    after_hit = any(paths[i] in observed for i in after[:k])
                    label = ("gain" if after_hit else "loss") if before_hit != after_hit else ("hit" if after_hit else "miss")
                    hit.setdefault(f"{mode}@{k}",Counter())[label] += 1
            if truncated[1] != views[2]:
                counts["two_card_mixed_error"] += 1
                examples.append((len(paths),len(scene["events"]),iid,number,views,truncated))
            if row["base"][2] != views[2]:
                counts["ordered_mixed_changed"] += 1
        changed[iid] = dict(counts)
    npaths, nevents, iid, number, views, truncated = min(examples)
    s = snapshots[iid]
    base = next(r["base"] for r in results["rows"] if r["id"] == iid)
    mismatch = set(views[1]) | set(truncated[0]) | set(views[2]) | set(truncated[1])
    example = {"selection": "first mixed error by (pool size, event count, target ID, removed PR)",
               "id": iid, "removed_pr": number, "pool_size": npaths, "n_events": nevents,
               "base_mix": base[2], "exact_text": views[1], "two_text": truncated[0],
               "exact_mix": views[2], "two_mix": truncated[1],
               "files": {p: {"hash": s["paths"][p], "cards": [[pr,ratio] for pr,ratio,edits in s["events"] if p in edits]}
                         for p in sorted(mismatch)}}
    assert set(snapshots)==set(changed) and len(examples)==results["counts"]["mix_err_two"]
    assert all(sum(x.values())==results["counts"]["queries"] for x in hit.values())
    return {"hit_transition": hit, "distinct_targets_changed": {name:sum(v.get(name,0)>0 for v in changed.values())
            for name in ("two_card_mixed_error","ordered_mixed_changed")}, "by_target":changed,"example":example}


if __name__ == "__main__":
    result = evaluate()
    raw = (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()
    file = HERE / "grade.json"
    if "--verify" in sys.argv:
        assert file.read_bytes() == raw
    else:
        file.write_bytes(raw)
    print(json.dumps({k:v for k,v in result.items() if k != "by_target"},indent=2))
