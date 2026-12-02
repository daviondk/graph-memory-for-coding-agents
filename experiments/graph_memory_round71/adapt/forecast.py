"""Prequential estimates. A read can vote for an expert only after its result arrives."""
from bisect import bisect_left
from collections import Counter
import heapq
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "prediction"))
import predict


def panels():
    yield from predict.panels()
    raw = predict.read(HERE.parent / "next_read_replication/episodes.json.gz")
    yield "run4", {
        sid: dict(unit=row["task"], repo=row["project"],
                  reads=[(start, end, path, ok) for start, end, ok, path in row["reads"]],
                  searches=sorted((end, paths) for _, end, _, paths in row["search"]))
        for sid, row in raw.items()
    }


def replay(ep):
    # Queue entries carry the old forecast and become visible only after completion.
    pending = []
    observed = []
    differences = [0, 0]
    out = {}
    search_times = [t for t, _ in ep["searches"]]
    for start, end, target, ok in ep["reads"]:
        while pending and pending[0][0] < start:
            _, _, address, success, old = heapq.heappop(pending)
            if success:
                observed.append((old["end"], address))
            if success and address is not None and "orders" in old and address != old["current"]:
                o = old["orders"]
                differences[old["z"]] += int(address in o["search_first"][:3]) - int(address in o["read_first"][:3])
        if pending:
            record = dict(exclude="pending_read")
        elif not observed or observed[-1][1] is None:
            record = dict(exclude="no_prior_complete")
        else:
            current_time, current = observed[-1]
            n = bisect_left(search_times, start)
            seen = ep["searches"][:n]
            z = int(bool(seen) and seen[-1][0] > current_time)
            base = predict.forecast(observed, seen)["orders"]
            search = base["search_mru"]
            recent = base["read_mru"]
            search_first = predict.unique(search + recent)
            read_first = base["read_first"]
            d = differences[z]
            g = sum(differences)
            rules = dict(gate=z, adaptive=int(d > 0) if d else z, pooled=int(g > 0) if g else z)
            orders = dict(search_first=search_first, read_first=read_first, search_mru=search,
                          vote_sum=base["raw"], vote_cap=base["cap"])
            for name, flag in rules.items():
                orders[name] = search_first if flag else read_first
            record = dict(z=z, current=current, rules=rules, differences=list(differences), orders=orders)
        out[str(start)] = record
        receipt = dict(record, end=end)
        heapq.heappush(pending, (float("inf") if end is None else end, start, target, ok, receipt))
    return out


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    for name, bank in panels():
        rows = {sid: replay(ep) for sid, ep in bank.items()}
        predict.save(HERE / (name + ".json.gz"), rows, verify)
        print(name, sum(len(v) for v in rows.values()))
