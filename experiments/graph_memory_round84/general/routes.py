"""Seal routes from causal sketches without joining historical targets or scoring answers."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys

import wide

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "history"))
from freeze import compact, hashfile, inputs
import plans as previous

MODES = ("Fused", "Adaptive", "UniformParts", "NearByte", "PlusByte")
EXTRA = {"NearByte": 0, "PlusByte": 1}


def load(name):
    data = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)


def store(name, value, verify):
    if verify:
        if load(name) != value:
            raise ValueError(f"{name} did not reproduce")
    else:
        data = compact(value) + b"\n"
        with (HERE/name).open("xb") as f:
            f.write(gzip.compress(data, mtime=0) if name.endswith(".gz") else data)


class Client(previous.Client):
    def write(self, words, replies=False):
        if self.mode not in EXTRA or len(words) <= 4:
            return super().write(words, replies)
        code, packed = wide.sketch(words, EXTRA[self.mode])
        self.filtered.append(len(self.codes))
        self.codes.append(code)
        self.widths.append(len(words))
        return [wide.reply(packed, j) for j in range(len(words))] if replies else []

    def route(self, q):
        if self.mode not in EXTRA:
            return super().route(q)
        stats = Counter()
        for i in self.filtered:
            d = self.widths[i]
            stats["filter_sources"] += 1
            if wide.start(d, EXTRA[self.mode]) == 0:
                return True, stats
            t, tags, _ = wide.inspect(self.codes[i], d, EXTRA[self.mode])
            stats["filter_positions"] += d
            if (q & wide.tc.mask(t)) in tags:
                return True, stats
        return False, stats

    def decode(self, i, q, payload):
        if self.mode not in EXTRA:
            return super().decode(i, q, payload)
        return wide.recover(self.codes[i], self.widths[i], q, payload, EXTRA[self.mode])


def forecasts():
    out = {}
    for panel, sid, task, project, rows in inputs():
        clients = [Client(mode) for mode in MODES]
        records = []
        for words, queries in rows:
            for c in clients:
                c.write(words)
            records.append([len(words), [[step, sum((1 << bit) for bit, c in enumerate(clients)
                                                  if c.route(q)[0])] for step, q in queries]])
        out[panel+"/"+sid] = [task, project, hashlib.sha256(compact(rows)).hexdigest(), records]
    return out


def seal():
    return dict(history_seal=hashfile(HERE.parent / "history" / "seal.json"), modes=list(MODES),
                files={f: hashfile(HERE/f) for f in ("PROTOCOL_RU.md","wide.py","routes.py","forecasts.json.gz")})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    store("forecasts.json.gz", forecasts(), args.verify)
    store("seal.json", seal(), args.verify)
    print("Verified route decisions." if args.verify else "Wrote sealed route decisions.")

