"""Freeze and verify shallow rank fusion without reading labels in the prediction stage."""
import argparse
from fractions import Fraction
import gzip
import json
from pathlib import Path
from policies import fuse

HERE = Path(__file__).resolve().parent
SECTIONS = ("retention", "holdout", "official")


def read(section, filename):
    return json.loads(gzip.decompress((HERE.parent / section / filename).read_bytes()))


def save(name, value, verify):
    path = HERE / name
    data = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if verify:
        old = path.read_bytes()
        assert (gzip.decompress(old) if name.endswith(".gz") else old) == data
    elif name.endswith(".gz"):
        path.write_bytes(gzip.compress(data, mtime=0))
    else:
        path.write_bytes(data)


def forecast():
    all_rows = {}
    for section in SECTIONS:
        data = read(section, "predictions.json.gz")
        rows = {}
        if section == "official":
            for item in data["rows"]:
                arms = item["arms"]
                rows[item["id"]] = fuse(arms["frequency"], arms["fifo2"])
                assert rows[item["id"]]["frequency_first"] == arms["mix_fifo"]
        else:
            modes = data.get("arms", data.get("modes"))
            for _, iid, _, _, ranks, _ in data["rows"]:
                arms = dict(zip(modes, ranks))
                rows[iid] = fuse(arms["frequency"], arms["fifo2"])
                if section == "holdout":
                    assert rows[iid]["frequency_first"] == arms["mix_fifo"]
        assert len(rows) == len(data["rows"])
        all_rows[section] = rows
    return all_rows


def score():
    predictions = read(HERE.name, "frozen.json.gz")
    report = {}
    for section, rows in predictions.items():
        if section == "official":
            gold = {item["id"]: set(item["gold"]) for item in read(section, "observed.json.gz")}
        else:
            gold = {iid: set(paths) for iid, paths, _ in read(section, "feedback.json.gz") if paths}
        assert set(gold) <= rows.keys()
        scores = {}
        for mode in next(iter(rows.values())):
            hits = []
            for iid, labels in gold.items():
                rank = next((r for r, p in enumerate(rows[iid][mode], 1) if p in labels), 0)
                hits.append(rank)
            n = len(hits)
            scores[mode] = {
                "n": n, "hit1": hits.count(1), "hit3": sum(bool(r) for r in hits),
                "mrr3": round(float(sum(Fraction(1, r) for r in hits if r) / n), 6),
                "slots": sum(len(rows[iid][mode]) for iid in gold),
            }
        report[section] = scores
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=("predict", "score"))
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if args.stage == "predict":
        out = forecast()
        save("frozen.json.gz", out, args.verify)
        print({k:len(v) for k,v in out.items()})
    else:
        out = score()
        save("results.json", out, args.verify)
        print(json.dumps(out))
