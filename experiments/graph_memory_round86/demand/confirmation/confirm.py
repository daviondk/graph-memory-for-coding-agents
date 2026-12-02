"""Evaluate the frozen read-history increment on disjoint July projects and Spring4."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R86 = HERE.parents[1]
EXP = R86.parent
R84 = EXP / "graph_memory_round84/actions"
R85 = EXP / "graph_memory_round85"
EXT = R86 / "external"
sys.path.insert(0, str(HERE.parent))
import study
sys.path.insert(0, str(EXP / "graph_memory_round83/behavior"))
import predict as historical


METHODS = ("Latest", "Search", "Read", "Blend", "SearchFillRead", "BlendSearchPool",
           "FreshGate5", "Window2_5", "Blend8")
read = study.load
require = study.require


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def sources():
    known = read(R85 / "transfer/catalog.json.gz")
    project_name = {sha256(("swe-rebench-r71/project/" + repo).encode()).hexdigest()[:20]: repo.lower().rstrip("/")
                    for repo, _ in known["july_pairs"]}
    spring_names = {m["repo"].lower().rstrip("/") for m in known["selected"].values() if not m["prior_project"]}
    require(len(set(project_name.values())) == 65 and not (spring_names & set(project_name.values())),
            "disjoint new-spring and full July project registries")
    seal = read(R84 / "seal.json")
    for f in ("inputs.json.gz", "targets.json.gz", "roster.json.gz"):
        require(digest(R84 / f) == seal["files"][f], "R84 input hash")
    require(digest(EXP / "graph_memory_round83/behavior/predict.py") == seal["r83_feature_code"], "R83 predictor")
    require(digest(HERE.parent / "study.py") == "1b0537ace65296dfe21da312fb93d961efdc16ead0fc30a85f9ef6d52e4f1f2c",
            "previously evaluated R86 predictor")
    roster = read(R84 / "roster.json.gz")
    bank = read(R84 / "inputs.json.gz")
    targets = read(R84 / "targets.json.gz")
    require(set(bank) == set(targets) == {s for s, m in roster.items() if m["status"] == "included"}, "July eligibility")
    for sid, events in sorted(bank.items()):
        meta = roster[sid]
        require(meta["project"] in project_name, "July project missing from disjoint roster")
        labels = dict(targets[sid])
        records = []
        before = 0
        for _, starts, receipts in events:
            accepted = [(step, labels[step]) for step in starts if labels[step]]
            if records:
                records[-1][1].extend(accepted)
            else:
                before += len(accepted)
            for _, start, val in sorted(receipts):
                if start == 0:
                    records.append((val, []))
        require(before + sum(len(c) for _, c in records) == meta["counts"].get("read_accepted", 0), "July coverage")
        yield "July" + meta["run"], sid, meta, records

    available = read(EXT / "availability.json")
    if available["next_run"] is not None:
        selected = read(EXT / "catalog.json.gz")["selected"]
        ledger = read(EXT / "ledger.json.gz")
        data = read(EXT / "inputs.json.gz")
        require(set(selected) == set(ledger) and set(data) == {s for s,m in ledger.items() if m["status"] == "included"},
                "new spring panel coverage")
        for sid, records in sorted(data.items()):
            meta = selected[sid]
            require(meta["repo"].lower().rstrip("/") in spring_names and meta["run"] == available["next_run"],
                    "eligible spring project and execution")
            require(sum(len(c) for _, c in records) == ledger[sid]["counts"]["eligible_reads"], "spring Read coverage")
            yield "Spring" + str(meta["run"]), sid, meta, records


def rerank(search, previous):
    srank = {v: i for i, v in enumerate(search, 1)}
    rrank = {v: i for i, v in enumerate(previous, 1)}
    known = sorted(srank.keys() | rrank.keys())
    # The score is a rational number; use exact arithmetic for all ties.
    def key(f):
        score = sum(Fraction(1, rank[f] + 10) for rank in (srank, rrank) if f in rank)
        return -score, srank.get(f, float("inf")), rrank.get(f, float("inf"))
    return sorted(known, key=key)


def advise(rows, past, searches, reads):
    arms0, known = study.candidates(rows, past)
    search = list(dict.fromkeys(f for row in reversed(rows) for f in row))
    recent = list(dict.fromkeys(reversed(past)))
    union = rerank(search, recent)
    arms = {name: arms0[name] for name in ("Latest", "Search", "Read", "Blend")}
    require(union[:5] == arms["Blend"] and set(union) == known, "independent fusion ranking")
    arms["SearchFillRead"] = list(dict.fromkeys(search + recent))[:5]
    search_set = set(search)
    arms["BlendSearchPool"] = [f for f in union if f in search_set][:5]
    qs = list(reversed(searches[-8:]))
    rs = list(reversed(reads[-8:]))
    pool, heads, meta = historical.propose(historical.encode(qs, rs))
    require(meta[3] == 1, "new search must be freshest")
    fresh = heads[historical.ARMS.index("FreshGate")]
    require(fresh == rows[-1][0], "FreshGate at search boundary")
    window = historical.vote(qs[:2])
    for name, head in (("FreshGate5", fresh), ("Window2_5", window)):
        arms[name] = [head] + [f for f in pool if f != head][:4]
    sr = list(dict.fromkeys(f for _, row in qs for f in row))
    rr = list(dict.fromkeys(f for _, f, _ in rs))
    arms["Blend8"] = rerank(sr, rr)[:5]
    require(all(set(v) <= known and len(set(v)) == len(v) <= 5 for v in arms.values()), "five visible candidates")
    require(all(len(arms[n]) == min(5, len(pool)) for n in ("FreshGate5", "Window2_5", "Blend8")),
            "equal truncated candidate budget")
    return arms, search_set, known


def evaluate(records):
    rows, past, searches, reads = [], [], [], []
    counts = Counter()
    clock = 0
    last_step = -1
    for words, calls in records:
        require(0 < len(words) <= 20 and len(set(words)) == len(words), "source width")
        clock += 1
        rows.append(words)
        searches.append((clock, words))
        arms, search, union = advise(rows, past, searches, reads)
        counts["forecasts"] += 1
        if calls:
            q = calls[0][1]
            counts["targets"] += 1
            counts["in_search"] += q in search
            counts["in_union"] += q in union
            for name in METHODS:
                counts[name] += q in arms[name]
            for other in ("Search", "Latest", "BlendSearchPool", "SearchFillRead", "Window2_5", "FreshGate5", "Blend8"):
                counts["won_" + other] += q in arms["Blend"] and q not in arms[other]
                counts["lost_" + other] += q not in arms["Blend"] and q in arms[other]
        for step, f in calls:
            require(step > last_step, "projected starts out of order")
            last_step = step
            past.append(f)
            clock += 1
            reads.append((clock, f, words[0]))
    require(counts["won_Search"] - counts["lost_Search"] == counts["Blend"] - counts["Search"], "fusion contrast")
    require(counts["Search"] <= counts["SearchFillRead"] and counts["BlendSearchPool"] <= counts["in_search"] and
            counts["Blend"] <= counts["in_union"], "pool limits")
    return dict(counts)


def summarize(rows):
    counts = study.pool(rows)
    require(len(rows) == len({r["task"] for r in rows}), "duplicate task/panel")
    primary = study.task_mean(rows, lambda d: d["Blend"] - d["Search"], "targets", 860733)
    return {"sessions": len(rows), "projects": len({r["project"] for r in rows}), "counts": dict(counts),
            "primary": primary, "supports": primary["ci95"] is not None and bool(primary["ci95"][0] > 0)}


def save(name, value, verify):
    path = HERE / name
    if verify or path.exists():
        require(read(path) == value, "archived data mismatch " + name)
    else:
        body = json.dumps(value, separators=(",", ":"), sort_keys=True).encode() + b"\n"
        with path.open("xb") as f:
            f.write(gzip.compress(body, mtime=0) if path.suffix == ".gz" else body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    require(__debug__, "run without -O")
    rows = [{"panel": panel, "session": sid, "task": m["task"], "project": m["project"], "counts": evaluate(records)}
            for panel, sid, m, records in sources()]
    require(len(rows) == len({r["session"] for r in rows}), "duplicate trajectory")
    panels = {p: summarize([r for r in rows if r["panel"] == p]) for p in sorted({r["panel"] for r in rows})}
    files = [HERE.parent / "study.py", HERE / "PROTOCOL_RU.md", R85 / "transfer/catalog.json.gz",
             EXP / "graph_memory_round83/behavior/predict.py", R84 / "seal.json", EXT / "availability.json"]
    files += [R84 / f for f in ("inputs.json.gz", "targets.json.gz", "roster.json.gz")]
    if read(EXT / "availability.json")["next_run"] is not None:
        files += [EXT / f for f in ("inputs.json.gz", "catalog.json.gz", "ledger.json.gz")]
    out = {"panels": panels, "portable": all(s["supports"] for s in panels.values()),
           "input_sha256": {p.relative_to(EXP).as_posix(): digest(p) for p in files}}
    save("task_metrics.json.gz", rows, args.verify)
    save("results.json", out, args.verify)
    for p,s in panels.items():
        c=s["counts"]
        print(p, "Hit@5 Blend/Search/Latest:", c["Blend"], c["Search"], c["Latest"], "/", c["targets"],
              "task-weighted delta:", s["primary"])


if __name__ == "__main__":
    main()
