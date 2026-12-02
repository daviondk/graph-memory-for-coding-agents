"""What can be inferred about paired top-1 decisions from published integer margins only."""
from math import comb
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from io72 import read, save


def feasible(n, ours, theirs):
    result = []
    for both in range(max(0,ours+theirs-n), min(ours,theirs)+1):
        won, lost = ours-both, theirs-both
        diff = won + lost
        p = min(1.0, 2 * sum(comb(diff,i) for i in range(min(won,lost)+1)) / 2**diff)
        result.append(dict(both=both, wins=won, losses=lost, neither=n-both-won-lost, paired_two_sided=p))
    return result


if __name__ == "__main__":
    metrics = read(HERE / "results.json")["itt"]["metrics"]
    counts = [i for i in range(100) if round(100*i/99,1)==68.7]
    assert counts==[68]
    rows={name:feasible(99,metrics[name]["first_relation_match1"], counts[0]) for name in ("text","recent","selected")}
    save(HERE / "published-bounds.json", rows, "--verify" in sys.argv)
    for k,data in rows.items():
        ps = [d["paired_two_sided"] for d in data]
        print(k, min(ps),max(ps),len(data))
