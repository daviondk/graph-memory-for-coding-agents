"""Interactive read decision on three frozen graph prefixes. Uses the Python standard library."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

HERE = Path(__file__).resolve().parent


def rank(scores, priorities):
    return sorted(scores.items(), key=lambda row: (-row[1], -priorities.get(row[0], 0), row[0]))[:8]


def compute_reference(which):
    uri = (HERE / "examples.sqlite").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return dict(db.execute("""SELECT member, COUNT(*) FROM incidence
                                  WHERE example = ? GROUP BY member""", (which,)))


def respond(which, priority=None, verify=False):
    state = json.loads((HERE / "client.json").read_bytes())[which - 1]
    priorities = {int(i): v for i, v in state["prior"].items()}
    scores = {int(i): v for i, v in state["scores"].items()}
    increments = {int(i): v for i, v in state["increments"].items()}
    baseline = state["base"]
    local = rank(scores, priorities)
    last, cutoff = local[-1]
    options = sorted(i for i, n in increments.items() if baseline + n >= cutoff)
    if priority is not None:
        if len(options) != 1:
            raise ValueError("This query has no single challenger; select example 2 or 3.")
        priorities[options[0]] = priority
    assert len(local) == 8 and cutoff > baseline  # Three shipped queries have this shape.
    minimum = (cutoff, priorities[last], -last)
    certificate = all((baseline+n, priorities.get(i,0), -i) < minimum for i,n in increments.items())
    if certificate:
        result = local
    else:
        whole = compute_reference(which)
        result = rank(whole, priorities)
    if verify:
        assert result == rank(compute_reference(which), priorities)
        if priority is None:
            assert result == [tuple(v) for v in state["rank"]]
    return dict(path=state["path"], prefix=state["append_prefix"], challenger_ids=options,
                challenger_priority=priority, decision="local" if certificate else "query SQLite",
                result=result, graph_queries_during_decision=int(not certificate))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=int, choices=(1,2,3), default=2)
    parser.add_argument("--priority", type=int, choices=range(33))
    parser.add_argument("--verify", action="store_true", help="Also query the independent SQLite answer after deciding.")
    args = parser.parse_args()
    print(json.dumps(respond(args.case,args.priority,args.verify),indent=2))
