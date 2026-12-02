"""Choose the reserved last read using only the published anonymous feature bank."""
from common import HERE, arguments, filehash, read, store

MODES = ("Direct", "Bridge", "Shuffled")


def rank(row, k):
    opened = row["open"]
    fixed, candidates = opened[:k-1], opened[k-1:k+5]
    query_weight, rare_weight, permutation = row["q"], row["r"], row["p"]
    def turns(doc):
        return [(set(q), set(r)) for q, r in row["d"][str(doc)]]
    anchors = []
    for doc in fixed:
        q, rare = max(turns(doc), key=lambda turn: sum(query_weight[t] for t in turn[0]),
                      default=(set(), set()))
        if q:
            rotated = {permutation[t] for t in rare}
            assert -1 not in rotated
            anchors.append((q, rare, rotated))
    covered = set().union(*(q for q, _, _ in anchors))
    evidence = {m: [] for m in MODES}
    for doc in candidates:
        best = dict.fromkeys(MODES, 0)
        for q, rare in turns(doc):
            if not q:
                continue
            # Twice the score keeps half-weight matches integral.
            direct = sum(query_weight[t] * (1 if t in covered else 2) for t in q)
            cap = max(query_weight[t] for t in q)
            bonus = {"Bridge": 0, "Shuffled": 0}
            for anchor_q, real, rotated in anchors:
                if anchor_q.isdisjoint(q):
                    continue
                for m, endpoint in (("Bridge", real), ("Shuffled", rotated)):
                    shared = rare & endpoint
                    if shared:
                        bonus[m] = max(bonus[m], min(cap, max(rare_weight[t] for t in shared)))
            best["Direct"] = max(best["Direct"], direct)
            for m, amount in bonus.items():
                best[m] = max(best[m], direct + 2 * amount)
        for m in MODES:
            evidence[m].append(best[m])
    arms = {name: v[:k] for name, v in row["base"].items()}
    arms["Open"] = opened[:k]
    for m in MODES:
        evidence_order = sorted(range(6), key=lambda i: (-evidence[m][i], i))
        final = min(range(6), key=lambda i: (2 * (i+1) + evidence_order.index(i)+1, i))
        arms[m] = fixed + [candidates[final]]
    return {"arms": arms, "reserve": candidates, "evidence_x2": evidence}


def predict():
    bank = read("blind.json.gz")
    assert len(bank) == 500 and [r["row"] for r in bank] == list(range(500))
    return [{"row": r["row"], "query_sha256": r["query_sha256"],
             **{str(k): rank(r, k) for k in (3, 5)}} for r in bank]


SEALED = ("PROTOCOL_RU.md", "sources.json", "common.py", "prepare.py", "predict.py",
          "blind.json.gz", "predictions.json.gz")


def check_seal():
    expected = read("seal.json")
    assert {name: filehash(HERE / name) for name in SEALED} == expected["sha256"]
    assert expected["questions"] == 500


if __name__ == "__main__":
    args = arguments()
    predictions = predict()
    store("predictions.json.gz", predictions, args.verify)
    store("seal.json", {"questions": len(predictions),
                        "sha256": {name: filehash(HERE / name) for name in SEALED}}, args.verify)
    check_seal()
    print("Frozen retrieval slates for", len(predictions), "questions at 2 budgets")

