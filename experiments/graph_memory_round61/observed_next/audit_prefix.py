"""Independent prefix check using last-occurrence loop erasure and archived R57 records."""
from collections import Counter
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
R57 = HERE.parents[1] / "graph_memory_round57/agent_trace"


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def erase(prefix):
    latest = {p: i for i, p in enumerate(prefix)}
    out = []
    pos = 0
    while pos < len(prefix):
        p = prefix[pos]
        out.append(p)
        pos = latest[p] + 1
    return out


if __name__ == "__main__":
    traces = {(s["issue"],s["actor"]): s for s in load(R57/"prefixes.json.gz")}
    saved = load(HERE/"predictions.json.gz")
    results = load(HERE/"results.json")
    assert len(traces) == len(saved) == 108
    summary = Counter()
    wins = Counter()
    for s in saved:
        original = traces[s["issue"],s["actor"]]
        positions = [(i,e[1]) for i,e in enumerate(original["events"]) if len(e)==3 and e[2]]
        changes = [(i,p) for j,(i,p) in enumerate(positions) if j==0 or positions[j-1][1]!=p]
        assert len(s["predictions"]) == max(0,len(changes)-1)
        for t,r in enumerate(s["predictions"],start=1):
            prefix = [p for _,p in changes[:t]]
            step,target = changes[t]
            assert step == r["step"] and target == r["target"]
            prior = list(dict.fromkeys(reversed(prefix)))[1:]
            interrupted = list(reversed(erase(prefix)))[1:]
            assert prior == r["ranks"]["mru"]
            assert interrupted+[p for p in prior if p not in interrupted] == r["ranks"]["stack"]
            for name,order in r["ranks"].items():
                assert len(prior)==len(order) and set(prior)==set(order)
                if order and order[0] == target:
                    wins[name] += 1
            summary["queries"] += 1
            summary["reachable"] += target in prior
    assert summary["queries"]==results["overall"]["all"]["n"]
    assert summary["reachable"]==results["overall"]["all"]["reachable"]
    assert all(v==results["overall"]["all"]["methods"][k]["hit1"] for k,v in wins.items())
    print(summary, wins)
