"""Sensitivity of billed calls to representing each unseen path separately."""
import argparse
from hashlib import sha256

from observed_replay import HERE, canonical, load, run, save


def compute():
    assert sha256((HERE/"UNKNOWN_PATHS_RU.md").read_bytes()).hexdigest() == "fe7212a96262a4bc2bffe7871639b6979b26e20977db57aa6c09e28bf5aa9477"
    old = load(HERE / "queries.json.gz")
    data = run(distinct_unknown=True)
    new = data["queries.json.gz"]
    assert len(new) == len(old)
    checks = 0
    reports = []
    for before, after in zip(old, new):
        assert (before["issue"], before["actor"]) == (after["issue"], after["actor"])
        for a,b in zip(before["rows"], after["rows"], strict=True):
            assert all(a[k] == b[k] for k in a if k != "arms")
            row = {}
            for key, vals in a["arms"].items():
                other = b["arms"][key]
                assert vals.get("body_bytes",0) == other.get("body_bytes",0)
                assert vals.get("posting_bytes",0) == other.get("posting_bytes",0)
                row[key] = other.get("posting_calls",0) - vals.get("posting_calls",0)
                checks += 1
            if any(row.values()):
                reports.append([before["issue"], before["actor"], a["step"], a["path"], row])
    return {"arm_windows_equal_ranks_and_payload": checks, "changed_calls": reports,
            "methods": data["results.json"]["total"]["arms"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    result = compute()
    if args.verify:
        assert canonical(load(HERE / "unknown-control.json")) == canonical(result)
    else:
        save(HERE / "unknown-control.json", result)
    print(result["arm_windows_equal_ranks_and_payload"], result["methods"])
