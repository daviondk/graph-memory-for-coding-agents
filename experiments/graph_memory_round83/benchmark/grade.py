"""Grade the frozen retrieval slates and resample complete evidence components."""
import random
from collections import Counter, defaultdict
from statistics import mean

from common import arguments, read, store
from predict import check_seal


def totals(rows):
    return {arm: {"all": sum(r["found"][arm] == r["ngold"] for r in rows),
                  "any": sum(r["found"][arm] > 0 for r in rows),
                  "mean_fraction": mean(r["found"][arm] / r["ngold"] for r in rows)}
            for arm in rows[0]["found"]}


def paired(rows):
    names = [a for a in rows[0]["found"] if a not in ("Bridge", "PaprRaw")]
    groups = sorted({r["component"] for r in rows})
    ci = {arm: [] for arm in names}
    grouped = {arm: Counter() for arm in names}
    count = Counter(r["component"] for r in rows)
    comparisons = {}
    for arm in names:
        changes = Counter()
        for row in rows:
            a = row["found"]["Bridge"] == row["ngold"]
            b = row["found"][arm] == row["ngold"]
            changes[a-b] += 1
            grouped[arm][row["component"]] += a-b
        comparisons[arm] = {"delta": (changes[1]-changes[-1])/len(rows),
                            "wins": changes[1], "losses": changes[-1], "ties": changes[0]}
    n = len(groups)
    extra = [(i, count[g]-1) for i, g in enumerate(groups) if count[g] > 1]
    differences = {arm: [(i, d[g]) for i, g in enumerate(groups) if d[g]] for arm, d in grouped.items()}
    rng = random.Random(830721)
    for _ in range(10000):
        freq = [0] * n
        for j in rng.choices(range(n), k=n):
            freq[j] += 1
        denom = n + sum(freq[j]*v for j, v in extra)
        for arm, diffs in differences.items():
            ci[arm].append(sum(freq[j]*v for j, v in diffs)/denom)
    for arm in names:
        ordered = sorted(ci[arm])
        comparisons[arm]["ci95"] = [ordered[249], ordered[9749]]
    return comparisons


def question_rows(labels, predictions, panel, k):
    selected = []
    for lab, forecast in zip(labels, predictions, strict=True):
        assert forecast["row"] == lab["row"]
        gold = set(lab[panel])
        if lab["abs"] or not gold:
            continue
        run = forecast[str(k)]
        arms = run["arms"]
        assert all(len(slate) == k and (arm == "PaprRaw" or len(set(slate)) == k)
                   for arm, slate in arms.items())
        fixed = set(arms["Open"][:-1])
        reserve = set(run["reserve"])
        assert len(reserve) == 6 and not reserve & fixed
        missing = gold - fixed
        reachable = not missing or len(missing) == 1 and missing <= reserve
        selected.append({"row": lab["row"], "component": lab["component"], "split": lab["split"],
                         "type": lab["type"], "ngold": len(gold),
                         "found": {arm: len(set(slate) & gold) for arm, slate in arms.items()},
                         "reserve_oracle": bool(reachable),
                         "bridge_bonus": any(a > b for a, b in zip(run["evidence_x2"]["Bridge"],
                                                                  run["evidence_x2"]["Direct"])),
                         "bridge_changed_direct": arms["Bridge"] != arms["Direct"],
                         "direct_changed_open": arms["Direct"] != arms["Open"],
                         "shuffled_changed_direct": arms["Shuffled"] != arms["Direct"]})
    return selected


def aggregate(rows, k):
    groups = Counter(r["component"] for r in rows)
    return {"n": len(rows), "components": len(groups), "largest_component": max(groups.values()),
            "types": dict(Counter(r["type"] for r in rows)), "methods": totals(rows),
            "k_ceiling": sum(r["ngold"] <= k for r in rows),
            "reserve_oracle": sum(r["reserve_oracle"] for r in rows),
            "bridge_bonus": sum(r["bridge_bonus"] for r in rows),
            "bridge_changed_direct": sum(r["bridge_changed_direct"] for r in rows),
            "direct_changed_open": sum(r["direct_changed_open"] for r in rows),
            "shuffled_changed_direct": sum(r["shuffled_changed_direct"] for r in rows),
            "bridge_minus": paired(rows),
            "by_type": {t: {"n": len(sub), "methods": totals(sub)} for t, sub in
                        ((t, [r for r in rows if r["type"] == t]) for t in sorted(set(r["type"] for r in rows)))}}


def grade():
    check_seal()
    labels, predictions, bank = read("labels.json.gz"), read("predictions.json.gz"), read("blind.json.gz")
    assert len(labels) == len(predictions) == len(bank) == 500
    assert {r["component"] for r in labels if r["split"] == "dev"}.isdisjoint(
        r["component"] for r in labels if r["split"] == "test")
    out = {"coverage": {"total": len(labels), "abstentions": sum(r["abs"] for r in labels),
                        "unique_history_sessions_summed": sum(r["unique_sessions"] for r in bank),
                        "indexed_user_turns_summed": sum(r["indexed_user_turns"] for r in bank),
                        "components_500": len({r["component"] for r in labels})}}
    for panel in ("declared", "user"):
        out[panel] = {}
        for k in (3, 5):
            rows = question_rows(labels, predictions, panel, k)
            out[panel][str(k)] = {part: aggregate(sub, k) for part, sub in
                                  (("all", rows), ("dev", [r for r in rows if r["split"] == "dev"]),
                                   ("test", [r for r in rows if r["split"] == "test"]))}
    assert [out["declared"][str(k)]["all"]["methods"]["PaprRaw"]["all"] for k in (3, 5)] == [426, 460]
    return out


if __name__ == "__main__":
    args = arguments()
    out = grade()
    store("results.json.gz", out, args.verify)
    p = out["declared"]["3"]["test"]
    print("Bridge-Direct on held-out declared All@3:", p["n"], p["bridge_minus"]["Direct"])

