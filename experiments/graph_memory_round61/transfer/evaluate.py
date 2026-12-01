"""Loss-mask transfer with real encoders, per-event SQL, and independent reference checks."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import gzip
import json
import sys
import platform
import sqlite3

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "faults"))
from fault_reader import FaultReader, FlushCache, R60
FIELDS = ("posting_bytes", "body_bytes", "posting_calls", "body_calls", "scan_bytes",
          "recovered0", "recovered1", "recovered2", "failed", "exact_hit")
from run_coverage import Hot, possible_losses, BlockStore, prepare, load
from run_lazy import GROUPS, source, identifiers
from summary_cache import SketchPolicy, XOR, encode, full, append as append_sketch
from lazy_reader import Cache, POST
sys.path.insert(0, str(R60 / "succinct"))
from formats import Encoder, unpack_list, EF, BIC, ROAR
from importlib.metadata import version

HASH = "ce2f1f9f437419ff1ece957f798e5bcbccab8f2502970f3f28adc06bdcdb85cb"
MASKS = ["clean", *map(str, range(5))]


class View:
    def get(self, key):
        data = super().get(key)
        if data and key[0] == POST and data[0] in (EF, BIC, ROAR):
            # Basic read interface; only the original compressed packet is ever resident.
            return full(unpack_list(data))
        return data


class StrongCache(View, Cache):
    pass


class StrongFlush(View, FlushCache):
    pass


class StrongHybrid(FaultReader):
    def __init__(self, store, hot, cap, method, mask):
        super().__init__(store, hot, cap, method, mask)
        self.encode_list = Encoder("best")
        self.decode_list = unpack_list
        self.cache = StrongFlush(cap)
        self.cache.flush = self.drain
        self.cache.busy = False


class StrongSketch(SketchPolicy):
    def __init__(self, store, hot, cap, kind):
        super().__init__(store, hot, kind, cap)
        self.encoder = Encoder("best")
        self.cache = StrongCache(cap)

    def admit(self, f, ids, record, stats):
        complete = self.encoder(ids)
        if self.kind is None:
            return complete
        alternative = encode(ids, XOR)
        return alternative if alternative[0] == XOR and len(alternative) < len(complete) else complete

    def after_write(self, j, files):
        for f in files:
            key = (POST, f)
            record = self.cache.items.get(key)
            if record is None:
                continue
            changed = (append_sketch(record, j) if record[0] == XOR
                       else self.encoder((*unpack_list(record), j)))
            self.cache.put(key, changed, refresh=False)


def case(path, repo, stream, calibration, handles):
    ops, oracle = prepare(stream, "B")
    fence = sum(op[0] == "w" for op in ops) // 2
    store = BlockStore(path, "filelist", True)
    handles.callback(store.close)
    ids = iter(identifiers(stream, "B"))
    gold = defaultdict(list)
    readers = {}
    logs = []
    for op in ops:
        if not readers and store.next_id == fence:
            store.close()
            store = BlockStore(path, "filelist")
            handles.callback(store.close)
            assert store.restore_rows == store.restore_payload == 0
            hot = Hot()
            for cap in (1024, 4096):
                for name, kind in (("exact", None), ("xor", XOR)):
                    readers[f"{cap}/{name}"] = StrongSketch(store, hot, cap, kind)
                for seed in (["clean"] if calibration else MASKS):
                    suppressed = frozenset(j for j in range(len(stream)) if seed != "clean"
                                           and sha256(f"{seed}/{repo}/{j}".encode()).digest()[0] < 128)
                    for name in ("count", "hybrid"):
                        readers[f"{cap}/{seed}/{name}"] = StrongHybrid(store, hot, cap, name, suppressed)
        if op[0] == "w":
            _, j, rev, files = op
            assert store.append(j, rev, files)
            for f in files:
                gold[f].append(j)
            if readers:
                old = possible_losses(hot, files)
                hot.append(j, files)
                lost = [(j, old[j]) for j in sorted(old) if j not in hot.live]
                for h in readers.values():
                    if isinstance(h, StrongHybrid):
                        h.after_committed(op[1], files, lost)
                    else:
                        h.after_write(op[1], files)
        else:
            t, sha, _ = next(ids)
            if not readers:
                continue
            _, f, tie, prior, expected = op
            row = {}
            for key, h in readers.items():
                if isinstance(h, StrongHybrid):
                    h.oracle = gold[f]
                    if f in h.known and f not in hot.lost_shared:
                        assert set(hot.incident.get(f, ())) == set(gold[f])
                rank, st = h.read(f, tie, prior)
                assert rank == expected and h.cache.size <= h.cache.limit
                values = [st[n] for n in FIELDS]
                if calibration and (key.endswith("exact") or key.endswith("count")):
                    cap = key.split("/")[0]
                    arm = "exact" if key.endswith("exact") else "notify"
                    assert values[:4] == calibration[f"{cap}/{arm}/best"]["queries"][len(logs)], (repo,t,key)
                row[key] = values
            logs.append(dict(t=t, sha=sha, prefix=store.next_id, anchor=f, arms=row))
    assert next(ids, None) is None
    store.close()
    return dict(oracle=oracle, head=stream[-1][0], logs=logs)


def totals(raw):
    out = {}
    for key, data in raw["cases"].items():
        panel, repo = key.split("/",1)
        dst = out.setdefault(panel, {})
        for row in data["logs"]:
            for arm, nums in row["arms"].items():
                stats = dst.setdefault(arm, dict(payload=0, calls=0, queries=0, scans=0, projects=Counter()))
                size = sum(nums[:2])
                stats["payload"] += size
                stats["calls"] += sum(nums[2:4])
                stats["scans"] += nums[4]
                stats["queries"] += 1
                stats["projects"][repo] += size
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    assert sha256((HERE/"PROTOCOL.md").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == HASH
    fp = HERE/"runs.json.gz"
    if args.verify:
        raw = load(fp)
        assert raw["protocol"] == HASH and len(raw["cases"]) == 18
        assert totals(raw) == load(HERE/"results.json")
        print("verified", len(raw["cases"]), "projects incl. calibration")
        return
    raw = dict(protocol=HASH, fields=FIELDS, python=platform.python_version(), sqlite=sqlite3.sqlite_version,
               pyroaring=version("pyroaring"), cases={})
    ref = load(R60/"succinct/runs.json.gz")
    with TemporaryDirectory(dir=HERE) as tmp:
        for group, streams in [("calibration",load(R60/"panel/events.json.gz")),
                               *((g, source(g)[0]) for g in GROUPS)]:
            for repo, stream in streams.items():
                p = Path(tmp)/"source.sqlite"
                data = ref["new/B/"+repo] if group == "calibration" else None
                with ExitStack() as handles:
                    raw["cases"][group+"/"+repo] = case(p, repo, stream, data, handles)
                p.unlink()
            print(group, "finished", flush=True)
    fp.write_bytes(gzip.compress(json.dumps(raw, separators=(",", ":"), sort_keys=True).encode(),mtime=0))
    (HERE/"results.json").write_text(json.dumps(totals(raw),indent=2,sort_keys=True)+"\n",encoding="utf-8")

if __name__ == "__main__":
    main()
