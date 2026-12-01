"""Paired trace replay. Run with python run.py; python run.py --verify checks archived data."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import gzip
import json
import platform
import sqlite3

from fault_reader import FaultReader, WIDTH, R59, R60
from summary_cache import SketchPolicy, XOR
from run_coverage import Hot, possible_losses, BlockStore, prepare, identifiers, load

HERE = Path(__file__).resolve().parent
PROTOCOL = "30d411b6efdbccc559850a8f8a27f3e62cd267b8cc2092ab8c505ea429356778"
FIELDS = ("posting_bytes", "body_bytes", "posting_calls", "body_calls", "scan_bytes",
          "recovered0", "recovered1", "recovered2", "failed", "exact_hit")
RATES = ("clean", "eighth", "half", "burst", "all")
BUDGETS = (1024, 4096)


def mask(repo, total, rate):
    def discard(j):
        coin = sha256(f"R61/{repo}/{j}".encode()).digest()[0]
        return {"clean": False, "eighth": coin < 32, "half": coin < 128,
                "burst": (j // 16) % 2 == 1, "all": True}[rate]
    return frozenset(j for j in range(total) if discard(j))


def case(path, repo, stream, schedule, reference):
    ops, digest = prepare(stream, schedule)
    total = sum(op[0] == "w" for op in ops)
    fence = total // 2
    store = BlockStore(path, "filelist", True)
    gold = defaultdict(list)
    reads = []
    ids = iter(identifiers(stream, schedule))
    readers = {}
    for op in ops:
        if store.next_id == fence and not readers:
            store.close()
            store = BlockStore(path, "filelist")
            assert store.restore_rows == store.restore_payload == 0
            hot = Hot()
            masks = {r: mask(repo, total, r) for r in RATES}
            for cap in BUDGETS:
                for name, kind in (("exact", None), ("xor", XOR)):
                    readers[f"{cap}/{name}"] = SketchPolicy(store, hot, kind, cap)
                for rate in RATES:
                    for m in WIDTH:
                        readers[f"{cap}/{rate}/{m}"] = FaultReader(store, hot, cap, m, masks[rate])
        if op[0] == "w":
            _, j, rev, files = op
            assert store.append(j, rev, files)
            for f in files:
                gold[f].append(j)
            if readers:
                old = possible_losses(hot, files)
                hot.append(j, files)
                lost = [(key, old[key]) for key in sorted(old) if key not in hot.live]
                for h in readers.values():
                    if isinstance(h, FaultReader):
                        h.after_committed(j, files, lost)
                    else:
                        h.after_write(j, files)
        else:
            t, commit, _ = next(ids)
            if not readers:
                continue
            _, f, tie, prior, expected = op
            ref = reference["logs"][len(reads)]
            assert (f, store.next_id) == (ref["anchor"], ref["prefix"])
            logged = {}
            for label, h in readers.items():
                if isinstance(h, FaultReader):
                    h.oracle = gold[f]
                    if f in h.known and f not in hot.lost_shared:
                        assert set(hot.incident.get(f, ())) == set(gold[f])
                rank, stats = h.read(f, tie, prior)
                assert rank == expected and h.cache.size <= h.cache.limit
                logged[label] = [stats[k] for k in FIELDS]
                cap, method = label.split("/", 1)
                if method in ("exact", "xor", "clean/count"):
                    arm = "notify" if method == "clean/count" else method
                    archived = ref["arms"][cap + "/" + arm]
                    for k in FIELDS[:5]:
                        assert stats[k] == archived.get(k, 0), (repo, t, label, k, stats, archived)
                    assert h.cache.size == archived["resident"]
            reads.append(dict(t=t, sha=commit, prefix=store.next_id, anchor=f, arms=logged))
    assert next(ids, None) is None and len(reads) == len(reference["logs"])
    mem = {}
    for key, h in readers.items():
        mem[key] = dict(peak=h.cache.inventory()["peak"])
        if isinstance(h, FaultReader):
            mem[key].update(h.resources)
    store.close()
    return dict(oracle=digest, git_head=stream[-1][0], fence=fence, logs=reads, memory=mem)


def aggregate(raw):
    groups = {}
    for key, entry in raw["cases"].items():
        panel, p, repo = key.split("/", 2)
        group = groups.setdefault(panel + "/" + p, {})
        for label, resources in entry["memory"].items():
            stats = Counter()
            for row in entry["logs"]:
                stats.update(dict(zip(FIELDS, row["arms"][label], strict=True)))
            cost = stats["posting_bytes"] + stats["body_bytes"]
            out = group.setdefault(label, dict(payload=0, calls=0, queries=0, repositories={}, resources=Counter(), counters=Counter()))
            out["payload"] += cost
            out["calls"] += stats["posting_calls"] + stats["body_calls"]
            out["queries"] += len(entry["logs"])
            out["repositories"][repo] = cost
            out["counters"].update(stats)
            out["resources"].update({k: v for k,v in resources.items() if k != "peak"})
    return groups


def main():
    parser = ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    protocol = (HERE / "PROTOCOL.md").read_bytes().replace(b"\r\n", b"\n")
    assert sha256(protocol).hexdigest() == PROTOCOL
    data = {"r60": R60 / "panel/events.json.gz", "r59": R59 / "holdout/events.json.gz"}
    hashes = {k: sha256(v.read_bytes()).hexdigest() for k, v in data.items()}
    fp = HERE / "runs.json.gz"
    if args.verify:
        raw = load(fp)
        assert raw["source_sha256"] == hashes and raw["protocol"] == PROTOCOL
        assert list(FIELDS) == raw["fields"] and len(raw["cases"]) == 24
        assert aggregate(raw) == json.loads((HERE / "results.json").read_text())
        print("verified 24 streams", sum(len(c["logs"]) for c in raw["cases"].values()), "query prefixes")
        return
    original = load(R60 / "coverage/runs.json.gz")["cases"]
    raw = dict(source_sha256=hashes, protocol=PROTOCOL, fields=FIELDS, python=platform.python_version(),
               sqlite=sqlite3.sqlite_version, cases={})
    with TemporaryDirectory(dir=HERE) as tmp:
        for panel, source in data.items():
            for repo, stream in load(source).items():
                for p in ("B", "long"):
                    old = ("new" if panel == "r60" else "r59") + "/" + p + "/" + repo
                    path = Path(tmp) / "cold.sqlite"
                    raw["cases"][panel + "/" + p + "/" + repo] = case(path, repo, stream, p, original[old])
                    path.unlink()
    fp.write_bytes(gzip.compress(json.dumps(raw, separators=(",", ":"), sort_keys=True).encode(),mtime=0))
    (HERE / "results.json").write_text(json.dumps(aggregate(raw), indent=2, sort_keys=True)+"\n", encoding="utf-8")
    print("ok", len(raw["cases"]), "streams")

if __name__ == "__main__":
    main()
