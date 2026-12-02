"""Exact three-stream rank-prefix retrieval and independent per-round byte accounting."""
import argparse
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import sys
import numpy as np

from prepare import HERE, SOURCES, R63, persist, read, uid

sys.path.insert(0, str(HERE.parent / "official"))
from archive import Archive, Reader, exhaustive, server_query

MODES = {"NRA": "nra", "MaskFloor": "floor", "CountFloor": "count_tail"}


def exact(rows):
    scores = Counter()
    for row in rows:
        for i, f in enumerate(row):
            scores[f] += Fraction(1, 61 + i)
    return sorted(scores, key=lambda f: (-scores[f], f))


def test_turns(storage, rule, width, target):
    stream = storage.packets(rule, width)
    header = next(stream)
    assert len(header) == (0 if rule == "nra" else 2)
    if header:
        fields = int.from_bytes(header, "little")
        assert fields >> 15 == 0
        assert [(fields >> (5 * j)) & 31 for j in range(3)] == storage.tail
    reader = Reader(storage.lengths, rule, header)
    seen = set()
    log = bytearray(header)
    extra = 0
    for pos, packet in enumerate(stream):
        expected = [listing[pos] for listing in storage.lists]
        decoded = [int.from_bytes(packet[j:j+width], "big") for j in range(0, 3 * width, width)]
        assert decoded == expected
        tags = []
        for source, f in enumerate(decoded):
            if f in seen:
                continue
            seen.add(f)
            other = [int(f in r) for s, r in enumerate(storage.lists) if s != source]
            tags.append(sum(other) if rule == "count_tail" else other[0] + 2 * other[1])
        annotation = packet[3 * width:]
        assert len(annotation) == (0 if rule == "nra" else (2 * len(tags) + 7) // 8)
        if rule != "nra":
            assert int.from_bytes(annotation, "little") == sum(t << (2*i) for i, t in enumerate(tags))
        log.extend(packet)
        extra += len(annotation)
        reader.advance(packet, width)
        top = reader.certified(5)
        if top is not None:
            assert list(top) == target[:5]
            assert len(log) == reader.entries * width + len(header) + extra
            return dict(bytes=len(log), rounds=reader.d, entries=reader.entries, flags=extra, header=len(header),
                        digest=sha256(log).hexdigest())
    raise AssertionError("exhausted without a top five")


def predict(bank):
    receipts = {}
    for q, meta in sorted(bank.items()):
        lists = meta["lists"]
        assert all(len(set(r)) == len(r) == 20 for r in lists)
        storage = Archive(lists)
        gold_free = exact(lists)
        assert exhaustive(lists) == gold_free
        sql_result = server_query(lists, 5)
        assert sql_result == gold_free[:5]
        width = max(2, ((meta["catalog_size"] - 1).bit_length() + 7)//8)
        meters = {}
        for w in set((width, 8)):
            costs = {key: test_turns(storage, mode, w, gold_free) for key, mode in MODES.items()}
            for field in ("rounds", "entries", "bytes", "flags", "header"):
                assert costs["MaskFloor"][field] == costs["CountFloor"][field]
            server = b"".join(v.to_bytes(w, "big") for v in sql_result)
            full = b"".join(v.to_bytes(w, "big") for line in zip(*lists, strict=True) for v in line)
            assert [int.from_bytes(server[i:i+w], "big") for i in range(0, len(server), w)] == gold_free[:5]
            for name, body, rounds, entries in (("Server", server, 1, 5), ("Full", full, 20, 60)):
                costs[name] = dict(bytes=len(body), rounds=rounds, entries=entries, flags=0, header=0,
                                   digest=sha256(body).hexdigest())
            meters[str(w)] = costs
        receipts[q] = dict(ranking=gold_free[:20], costs=meters, width=width, files=len(gold_free))
    return receipts


def scores(order, hits, ngold):
    places = [i for i, f in enumerate(order, 1) if f in hits]
    top = [r for r in places if r <= 5]
    return {"Recall@5": len(top) / ngold, "Recall@10": sum(r <= 10 for r in places) / ngold,
            "Recall@20": len(places) / ngold, "Hit@5": int(bool(top)), "MRR@5": 1 / min(top) if top else 0}


def grade(bank, predictions):
    references = read(R63 / "evaluation-inputs.json.gz")
    mapped = {uid("query", q): q for q in references["bm25"]}
    assert len(mapped) == 58
    out = {}
    for key, rec in bank.items():
        q = mapped[key]
        lists = rec["lists"]
        source_labels = [references[s][q] for s in SOURCES]
        ngold = source_labels[0]["n_gold"]
        hits = {listing[r-1] for listing, ref in zip(lists, source_labels, strict=True) for r in ref["ranks"] if r <= 20}
        assert len(hits) <= ngold
        out[key] = {}
        for tag, listing, ref in zip(SOURCES, lists, source_labels, strict=True):
            assert uid("repo", ref["repo"]) == rec["project"] and uid("version", ref["base"]) == rec["base"]
            assert ngold == ref["n_gold"]
            assert sorted(i for i, f in enumerate(listing, 1) if f in hits) == sorted(r for r in ref["ranks"] if r <= 20)
            measured = scores(listing, hits, ngold)
            measured["MRR"] = 1/min(ref["ranks"]) if ref["ranks"] else 0
            assert set(ref["official"]) == {"MRR", "Recall@5", "Recall@10", "Recall@20"}
            assert all(abs(ref["official"][col] - measured[col]) < 1e-12 for col in ref["official"])
            out[key][tag] = measured
        out[key]["RRF"] = scores(predictions[key]["ranking"], hits, ngold)
    return out


def summarize(bank, log, grades):
    keys = sorted(bank)
    projects = sorted({r["project"] for r in bank.values()})
    idx = np.array([projects.index(bank[q]["project"]) for q in keys])
    draws = np.random.default_rng(870114).integers(len(projects), size=(10000,len(projects)))
    counts = np.bincount(idx)[draws].sum(1)
    result = {}
    for outw in ("native", "8"):
        all_costs = [log[q]["costs"][str(log[q]["width"]) if outw == "native" else outw] for q in keys]
        totals = {rule: {field: sum(m[rule][field] for m in all_costs)
                         for field in ("bytes", "rounds", "entries", "header", "flags")}
                  for rule in (*MODES, "Server", "Full")}
        contrasts = {}
        for overhead in (0, 8):
            def charging(m, name):
                return m[name]["bytes"] + overhead * m[name]["rounds"]
            vals = np.array([charging(m, "NRA") - charging(m, "MaskFloor") for m in all_costs])
            sample = np.bincount(idx, weights=vals)[draws].sum(1) / counts
            contrasts[str(overhead)] = dict(mean=float(vals.mean()), ci=np.quantile(sample,[.025,.975]).tolist(),
                        wins=int(sum(vals>0)), ties=int(sum(vals==0)), losses=int(sum(vals<0)))
        result[outw] = dict(totals=totals, saving=contrasts)
    quality = {m: {k:float(np.mean([grades[q][m][k] for q in keys])) for k in grades[keys[0]][m]}
               for m in (*SOURCES, "RRF")}
    return dict(n=len(keys), projects=len(projects), versions=len({r["base"] for r in bank.values()}),
                catalog_range=[min(z["catalog_size"] for z in bank.values()), max(z["catalog_size"] for z in bank.values())],
                widths=dict(Counter(str(row["width"]) for row in log.values())), costs=result, quality=quality)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if not __debug__:
        cli.error("run without -O")
    bank = read(HERE / "inputs.json.gz")
    assert len(bank) == 54
    forecasts = predict(bank)
    persist("receipts.json.gz", forecasts, args.verify)
    grades = grade(bank, read(HERE / "receipts.json.gz"))
    persist("quality.json.gz", grades, args.verify)
    summary = summarize(bank, forecasts, grades)
    files = [HERE / "inputs.json.gz", HERE / "PROTOCOL_RU.md", HERE / "prepare.py", HERE / "evaluate.py",
             HERE / "receipts.json.gz", R63 / "evaluation-inputs.json.gz", HERE.parent / "official/archive.py"]
    summary["digests"] = {p.relative_to(HERE.parents[1]).as_posix(): sha256(p.read_bytes()).hexdigest() for p in files}
    persist("results.json", summary, args.verify)
    print(summary["widths"], summary["catalog_range"], summary["projects"], summary["versions"])
    print(summary["costs"]["native"], summary["quality"])
