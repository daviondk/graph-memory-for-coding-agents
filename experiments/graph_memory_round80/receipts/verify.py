"""Verify exact rational fusion over the serialized receipts and reproduce aggregate scores."""
from fractions import Fraction

from grade import run as score
from predict import HERE, OLD, read, run as predict


def main():
    predict(True)
    ledger = read(OLD / "official/history-ledger.json.gz")["rows"]
    assert len({(repo.lower(), int(source.rsplit("-", 1)[1])) for repo, source, status in ledger}) == len(ledger)
    values = read(HERE / "predictions.json.gz")["rows"]
    for row in values:
        counts = {}
        for path, (cards, history) in row["evidence"].items():
            votes = [(sid, Fraction(1, 60 + pos)) for _, sid, pos in cards]
            votes.extend((sid, Fraction(1,61)) for sid in history)
            sources = set(sid for sid, weight in votes)
            counts[path] = (sum(w for _,w in votes),
                            sum(max(w for key,w in votes if key == sid) for sid in sources))
        for col, method in enumerate(("JointSum", "JointPR")):
            top = sorted(row["pool"], key=lambda p: -counts[p][col])[:3]
            assert row["arms"][method] == top
    score(True)
    print("Validated canonical PR identities, rational votes and sealed scores for", len(values), "assignments.")


if __name__ == "__main__":
    main()
