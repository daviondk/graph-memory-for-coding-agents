"""Fit once on Spring0; replay a single selected plan per held-out session and price."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import struct
import numpy as np

from planner import DIRECT, R86, ROOT, cost, replay

HERE = Path(__file__).resolve().parent
TARIFFS = (0, 1.5, 4)
SEED = 87031


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def persist(name, data, verify):
    path = HERE / name
    body = (json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
    if verify:
        assert read(path) == json.loads(body), name
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(body, mtime=0) if path.suffix == ".gz" else body)


def panels():
    catalog = read(ROOT / "graph_memory_round85/transfer/catalog.json.gz")
    native = read(R86 / "adaptive_read/correction/native.json.gz")
    spring = {s: m for s, m in catalog["selected"].items()
              if not m["prior_project"] and m["run"] == 0 and s in native}
    july = {s: m for s, m in read(ROOT / "graph_memory_round84/actions/roster.json.gz").items()
            if m["status"] == "included"}
    project_names = {sha256(("swe-rebench-r71/project/" + repo).encode()).hexdigest()[:20]: repo.lower().rstrip("/")
                     for repo, _ in catalog["july_pairs"]}
    assert len({m["project"] for m in spring.values()}) == 75
    assert len(project_names) == 65 and {m["project"] for m in july.values()} <= set(project_names)
    assert not ({m["repo"].lower().rstrip("/") for m in spring.values()} & set(project_names.values()))
    out = {}
    for sid, meta in sorted((spring | july).items()):
        srch, opened = native[sid]
        if sid in spring:
            label = "Spring0"
        else:
            label = "July" + meta["run"]
            codes = {file for _, words in srch for file in words} | {file for _, _, file in opened}
            remap = {f: int(sha256(f"r84/key/{sid}/{f}".encode()).hexdigest()[:13], 16) for f in codes}
            assert len(set(remap.values())) == len(codes)
            srch = [(t, [remap[f] for f in row]) for t, row in srch]
            opened = [(s, e, remap[f]) for s, e, f in opened]
        assert all(s < e for s, e, _ in opened)
        out.setdefault(label, {})[sid] = (meta["task"], meta["project"], srch, opened)
    assert {p: len(s) for p, s in out.items()} == {"Spring0": 99, "July3": 108, "July4": 108}
    assert sorted(x[0] for x in out["July3"].values()) == sorted(x[0] for x in out["July4"].values())
    return out


def controls(bank):
    rows = {}
    for sid, (task, project, search, opened) in bank.items():
        fixed = {a: replay(search, opened, direct=a) for a in DIRECT}
        forced = {a: replay(search, opened, choose=lambda x, a=a: a) for a in DIRECT[:2]}
        gates = [r["gate"] for r in forced.values()]
        assert (gates[0] is None) == (gates[1] is None)
        assert gates[0] is None or gates[0]["x"] == gates[1]["x"]
        assert len({(r["reads"], r["hits"]) for r in (*fixed.values(), *forced.values())}) == 1
        rows[sid] = dict(project=project, task=task, direct=fixed, forced=forced)
    return rows


def train(rows):
    eligible = [r for r in rows.values() if r["forced"]["InternPool"]["gate"] is not None
                and r["forced"]["InternPool"]["reads"]]
    x = np.array([r["forced"]["InternPool"]["gate"]["x"] for r in eligible])
    mu, sd = x.mean(axis=0), x.std(axis=0)
    sd = np.where(sd == 0, 1, sd)
    z = (x - mu) / sd
    models = {}
    for latency in TARIFFS:
        y = np.array([cost(r["forced"]["HybridLRU"], latency) - cost(r["forced"]["InternPool"], latency)
                      for r in eligible])
        # Solve the centered ridge problem, then fold feature scaling into the six coefficients.
        coef = np.linalg.solve(z.T @ z + 10 * np.eye(z.shape[1]), z.T @ (y - y.mean())) / sd
        intercept = y.mean() - np.dot(mu, coef)
        weights = [float(intercept), *map(float, coef)]
        block = struct.pack(">6d", *weights)
        assert list(struct.unpack(">6d", block)) == weights
        models[str(latency)] = dict(weights=weights, payload_bytes=len(block), train_n=len(y),
                                    train_mean=float(y.mean()), train_pref="HybridLRU" if y.mean() < 0 else "InternPool")
    return models


def decide(model, x):
    intercept, *weights = model["weights"]
    return "HybridLRU" if intercept + sum(v * w for v, w in zip(x, weights, strict=True)) < 0 else "InternPool"


def evaluate(bank, rows, models):
    for sid, (_, _, search, opened) in bank.items():
        r = rows[sid]
        r["routed"] = {}
        for price, model in models.items():
            online = replay(search, opened, choose=lambda x: decide(model, x))
            choice = online["gate"]["choice"] if online["gate"] else "InternPool"
            # Physical state, packet counts, feature and decision must reproduce the isolated branch exactly.
            assert online == r["forced"][choice]
            simple = replay(search, opened, choose=lambda x: model["train_pref"])
            assert simple == r["forced"][model["train_pref"]]
            r["routed"][price] = {"chosen": choice, "observed": dict(sql=online["sql"], bytes=online["bytes"],
                                        peak=online["peak"]), "simple": model["train_pref"]}
    return rows


def delta(diff, groups, draw, alpha):
    vals = np.array(diff)
    weights = np.bincount(groups)
    draws = np.bincount(groups, weights=vals)[draw].sum(axis=1) / weights[draw].sum(axis=1)
    return dict(mean=float(vals.mean()), interval=np.quantile(draws, [alpha / 2, 1 - alpha / 2]).tolist(),
                wins=int(sum(vals < -1e-8)), losses=int(sum(vals > 1e-8)),
                ties=int(sum(abs(vals) <= 1e-8)))


def summarize(rows):
    active = [r for r in rows.values() if r["direct"]["InternPool"]["reads"]]
    unique = sorted({r["project"] for r in active})
    ids = [unique.index(r["project"]) for r in active]
    draws = np.random.default_rng(SEED).integers(len(unique), size=(10000, len(unique)))
    result = dict(sessions=len(rows), active=len(active), projects=len(unique),
                  opens=sum(r["direct"]["InternPool"]["reads"] for r in active),
                  source_occurrences=sum(r["direct"]["InternPool"]["hits"] for r in active),
                  gated=sum(r["forced"]["InternPool"]["gate"] is not None for r in rows.values()), prices={})
    for latency in TARIFFS:
        price = str(latency)
        selected = []
        values = {a: [] for a in (*DIRECT, "global_choice", "branch_oracle", "direct_oracle", "forced_hybrid", "forced_intern")}
        choices = Counter()
        for r in active:
            held = r["forced"]
            choice = r["routed"][price]["chosen"]
            selected.append(cost(held[choice], latency))
            for a in DIRECT:
                values[a].append(cost(r["direct"][a], latency))
            fh, fi = cost(held["HybridLRU"], latency), cost(held["InternPool"], latency)
            if held[choice]["gate"] is not None:
                choices[choice] += 1
                choices["oracle_H" if fh < fi else "oracle_I" if fi < fh else "oracle_tie"] += 1
                if fh != fi:
                    choices["oracle_agree" if selected[-1] == min(fh, fi) else "oracle_disagree"] += 1
            values["global_choice"].append(cost(held[r["routed"][price]["simple"]], latency))
            values["branch_oracle"].append(min(fh, fi))
            values["direct_oracle"].append(min(values[a][-1] for a in DIRECT))
            values["forced_hybrid"].append(fh)
            values["forced_intern"].append(fi)
        result["prices"][price] = dict(choices=dict(choices), modeled_us_per_open=float(np.mean(selected)),
            comparator_macro={a: float(np.mean(v)) for a, v in values.items()},
            selected_minus={a: delta(np.subtract(selected, v), ids, draws, 0.05 / 3 if a in DIRECT else 0.05)
                            for a, v in values.items()})
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    if not __debug__:
        cli.error("use Python without -O")
    bank = panels()
    rows = {"Spring0": controls(bank["Spring0"])}
    models = train(rows["Spring0"])
    summary = {}
    for p in ("July3", "July4"):
        rows[p] = evaluate(bank[p], controls(bank[p]), models)
        summary[p] = summarize(rows[p])
    artifacts = [HERE / name for name in ("PROTOCOL_RU.md", "ADDRESS_SCHEMA_RU.md", "planner.py", "evaluate.py")]
    artifacts += [R86 / "adaptive_read/correction/native.json.gz", R86 / "pushdown/study.py", R86 / "pushdown/wire.py",
                  ROOT / "graph_memory_round85/transfer/catalog.json.gz", ROOT / "graph_memory_round84/actions/roster.json.gz"]
    hashes = {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in artifacts}
    persist("sessions.json.gz", rows, args.verify)
    persist("results.json", dict(models=models, panels=summary, input_sha256=hashes), args.verify)
    print(json.dumps({p: {"active": s["active"], "primary": s["prices"]["1.5"]} for p, s in summary.items()}))


if __name__ == "__main__":
    main()
