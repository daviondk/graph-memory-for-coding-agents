"""Replay three-slot memory decisions from public per-card projections."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "sota_round"
DEFAULT_HOME = "D:/CodexResearch/x20-official-vibe/VibeMemBench"
METHODS = ("prior_files", "action_receipt", "raw_bm25", "echo_capped")


def serialize(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def rebuild_cards(base):
    import pyarrow.parquet as pq

    sys.path[:0] = [str(OLD / "vibe_memory"), str(OLD / "prior_files"), str(base / "scripts")]
    from path_probe import extract
    from policy import valid

    targets = pq.read_table(base / "benchmark/test.parquet", columns=["instance_id", "repo", "language"]).to_pylist()
    rows = []
    for target in sorted(targets, key=lambda x: x["instance_id"]):
        iid = target["instance_id"]
        cards = {}
        for method in METHODS:
            source = base / "outputs/memory" / method / target["language"] / iid / "memory.json"
            record = json.loads(source.read_bytes())
            assert (record["instance_id"], record["repo"], record["method"]) == (iid, target["repo"], method)
            items = record["retrieved"]
            assert len(items) == 1
            item = items[0]
            sid = item["source_session_id"]
            repo, older = sid.rsplit("-", 1)
            other_repo, newer = iid.rsplit("-", 1)
            assert repo == other_repo and int(older) < int(newer)
            body = item["content"]
            if method == "prior_files":
                entries = [line.partition(" — ")[0].strip() for line in body.splitlines()[1:]
                           if not line.startswith("Test command with observed passing output")]
            else:
                entries = extract(body, target["repo"])
            paths = list(dict.fromkeys(path for path in entries if valid(path)))[:3]
            cards[method] = {"session": sid, "paths": paths, "content_sha256": sha256(body.encode()).hexdigest()}
        rows.append({"id": iid, "repo": target["repo"], "cards": cards})
    assert len(rows) == len({row["id"] for row in rows}) == 111
    return rows


def predict(row):
    cards = row["cards"]
    pooled = list(dict.fromkeys(path for method in METHODS for path in cards[method]["paths"]))
    seen_by = {p: [m for m in METHODS if p in cards[m]["paths"]] for p in pooled}
    sessions = {p: sorted({cards[m]["session"] for m in seen_by[p]}) for p in pooled}

    def sort_remaining(support):
        return pooled[:1] + sorted(pooled[1:], key=lambda p: -len(support[p]))[:2]

    arms = {"one": cards["prior_files"]["paths"], "fill": pooled[:3],
            "sources": sort_remaining(sessions), "cards": sort_remaining(seen_by)}
    for arm in ("cards", "sources", "fill"):
        assert arms[arm][:1] == pooled[:1] and len(arms[arm]) == min(3, len(pooled))
    return {"id": row["id"], "repo": row["repo"], "pooled": pooled,
            "arms": arms, "sources": sessions, "cards": seen_by}


def persist(path, value, verify):
    data = serialize(value)
    if verify:
        assert path.read_bytes() == data, path.name
    else:
        path.write_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true", help="Project original benchmark outputs using the prior environment")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    src = HERE / "cards.json"
    if args.rebuild:
        cards = rebuild_cards(Path(os.environ.get("VIBE_BENCH_HOME", DEFAULT_HOME)))
        persist(src, cards, args.verify)
    else:
        cards = json.loads(src.read_bytes())
    rows = [predict(row) for row in cards]
    persist(HERE / "predictions.json", rows, args.verify)
    print(f"{len(rows)} tasks, {len(METHODS)*len(rows)} source cards, {len(rows)*4} predictions")


if __name__ == "__main__":
    main()
