"""Independently verify measurements and bound what a deterministic prefix rule could achieve."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import math
import statistics
import struct

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
RULES = ("InternPool", "HybridLRU")


def read(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def time(row, latency):
    return (Fraction(1000000 * row["bytes"], 32768) + Fraction(str(latency)) * 1000 * row["sql"]) / row["reads"]


def run():
    data = read(HERE / "sessions.json.gz")
    report = read(HERE / "results.json")
    for p, h in report["input_sha256"].items():
        assert sha256((EXP / p).read_bytes()).hexdigest() == h
    clocks = read(EXP / "graph_memory_round86/adaptive_read/correction/native.json.gz")
    output = {}
    for panel in ("July3", "July4"):
        bank = data[panel]
        a = report["panels"][panel]
        active = {}
        for sid, row in bank.items():
            events, opens = clocks[sid]
            evaluated = [(s, f) for s, e, f in opens if events and events[0][0] < s]
            counts = (len(evaluated), sum(sum(t < s and f in words for t, words in events) for s, f in evaluated))
            assert all((m["reads"], m["hits"]) == counts for m in [*row["forced"].values(), *row["direct"].values()])
            if counts[0]:
                active[sid] = row
        assert len(active) == a["active"]
        output[panel] = {}
        for delay, model in report["models"].items():
            weight = model["weights"]
            # Exact rational objective; bounds group identical observable features.
            families = defaultdict(list)
            online = []
            constant = []
            individual_best = []
            trial = Counter()
            empty = no_open = gate_count = zero_bytes = branch_bytes = 0
            direct = {arm: [] for arm in ("HybridLRU", "InternPool", "PlusBoth")}
            sql = total_bytes = 0
            for sid, row in active.items():
                hi, it = row["forced"]["HybridLRU"], row["forced"]["InternPool"]
                gate = it["gate"]
                for arm in direct:
                    direct[arm].append(time(row["direct"][arm], delay))
                if gate:
                    gate_count += 1
                    empty += gate["prefix_sources"] == 0
                    no_open += gate["opens"] == 0
                    branch_bytes += gate["image_bytes"]
                    zero_bytes += gate["image_bytes"] == 0
                    # Re-evaluate the serialized 48-byte coefficient row with the five public features.
                    coeff = struct.unpack(">6d", struct.pack(">6d", *weight))
                    pred = coeff[0] + sum(w*x for w, x in zip(coeff[1:], gate["x"], strict=True))
                    pick = "InternPool" if pred >= 0 else "HybridLRU"
                    key = tuple(gate["x"])
                else:
                    assert (hi["bytes"], hi["sql"]) == (it["bytes"], it["sql"])
                    pick = "InternPool"
                    key = None
                hc, ic = time(hi, delay), time(it, delay)
                actual = row["routed"][delay]
                assert actual["chosen"] == pick
                assert all(actual["observed"][k] == row["forced"][pick][k] for k in ("bytes", "sql", "peak"))
                sql += actual["observed"]["sql"]
                total_bytes += actual["observed"]["bytes"]
                online.append(time(row["forced"][pick], delay))
                constant.append(time(row["forced"][model["train_pref"]], delay))
                individual_best.append(min(hc, ic))
                families[key].append((hc, ic))
                trial.update(it["work"])
            perfect_total = sum(min(sum(h for h, i in group), sum(i for h, i in group)) for group in families.values())
            different = {key: members for key, members in families.items()
                         if any(h < i for h, i in members) and any(i < h for h, i in members)}
            best_visible = perfect_total / len(online)
            avg_online = statistics.mean(online)
            avg_future = statistics.mean(individual_best)
            assert avg_future <= best_visible <= avg_online
            prior = a["prices"][delay]
            assert math.isclose(prior["modeled_us_per_open"], float(avg_online), abs_tol=1e-8)
            for arm, vals in direct.items():
                assert math.isclose(prior["selected_minus"][arm]["mean"], float(avg_online-statistics.mean(vals)), abs_tol=1e-8)
            assert math.isclose(prior["selected_minus"]["global_choice"]["mean"], float(avg_online-statistics.mean(constant)), abs_tol=1e-8)
            output[panel][delay] = dict(gated=gate_count, before_any_prior_search=empty, before_any_prior_open=no_open,
                sum_inherited_image_bytes=branch_bytes, empty_image=zero_bytes, encoding_work=dict(trial),
                sql=sql, bytes=total_bytes, unique_gate_feature_vectors=len(families) - (None in families),
                conflicting_vectors=len(different), sessions_in_conflicting_vectors=sum(map(len, different.values())),
                perfect_observable_us=float(best_visible), perfect_hindsight_us=float(avg_future),
                irreducible_sample_regret_us=float(best_visible - avg_future), learnable_sample_gap_us=float(avg_online-best_visible))
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect", action="store_true")
    args = cli.parse_args()
    if not __debug__:
        cli.error("use Python without -O")
    findings = run()
    path = HERE / "audit.json"
    if args.collect:
        with path.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(findings, out, sort_keys=True, indent=2)
            out.write("\n")
    else:
        assert read(path) == findings
    print(json.dumps({p: s["1.5"] for p, s in findings.items()}))
