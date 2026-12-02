"""Reproduce the frozen read policies offline from verified local edge observations."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

ROOT = Path(__file__).resolve().parent
METHODS = ("BASE", "EDGE", "SWAP", "RANDOM")
STOP = set("""the these those this that with without for and are was were from into than then when where
have has also use used using will should would does some issue issues fix bug allow need needs add
change changes only code file files openlibrary qutebrowser tests test scripts init python lib""".split())


def tokens(s):
    return {t for t in re.findall("[a-z0-9]+", s.lower()) if len(t) >= 3 and t not in STOP}


def lexical(path, terms):
    p = PurePosixPath(path)
    return 2 * len(tokens(p.stem) & terms) + len(tokens(str(p.parent)) & terms)


def digest(b):
    return hashlib.sha256(b).hexdigest()


def pack(rows):
    return b"".join((json.dumps(x, separators=(",", ":"), ensure_ascii=True) + "\n").encode() for x in rows)


def save(name, rows):
    raw = pack(rows)
    (ROOT / name).write_bytes(gzip.compress(raw, mtime=0))
    return digest(raw)


def load(name):
    return [json.loads(x) for x in gzip.decompress((ROOT / name).read_bytes()).splitlines()]


def read_policy(row):
    paths = row["ranking"]
    base = paths[:3]
    pred = {m: base for m in METHODS}
    flags = {"active": False, "pool": 0, "positive": False}
    if len(base) < 3 or not row["anchors_ok"]:
        return pred, flags
    paths_a, paths_c = (set(row[n]) for n in ("imports_a", "imports_c"))
    terms = set(row["terms"])
    by_signal = lambda p: (-lexical(p, terms), p)
    real = sorted(paths_a - paths_c - set(paths), key=by_signal)
    decoy = sorted(paths_c - paths_a - set(paths), key=by_signal)
    n = min(len(real), len(decoy), 4)
    flags.update(pool=n, positive=bool(real and lexical(real[0], terms) > 0))
    if not n or not flags["positive"]:
        return pred, flags
    rand = min(real[:n], key=lambda p: digest(f"7703/{row['id']}/{row['run']}/{p}".encode()))
    pred.update(EDGE=base[:2]+[real[0]], SWAP=base[:2]+[decoy[0]], RANDOM=base[:2]+[rand])
    assert all(len(v) == len(set(v)) == 3 for v in pred.values())
    assert all(pred[m][2] not in paths for m in ("EDGE","SWAP","RANDOM"))
    flags["active"] = True
    return pred, flags


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    inputs = load("inputs.jsonl.gz")
    rows = []
    for r in inputs:
        pred, flags = read_policy(r)
        rows.append({"id": r["id"], "run": r["run"], "pred": pred, **flags})
    raw = pack(rows)
    if args.verify:
        assert raw == gzip.decompress((ROOT / "predictions.jsonl.gz").read_bytes())
        assert digest(raw) == json.loads((ROOT / "prediction_manifest.json").read_text())["predictions_sha256"]
    else:
        m = {"inputs_sha256": digest(pack(inputs)), "predictions_sha256": save("predictions.jsonl.gz", rows),
             "tasks": len({r["id"] for r in rows}), "runs": len(rows),
             "activated": sum(x["active"] for x in rows)}
        (ROOT / "prediction_manifest.json").write_text(json.dumps(m, indent=2)+"\n")
    print(len(rows), digest(raw))


if __name__ == "__main__":
    main()
