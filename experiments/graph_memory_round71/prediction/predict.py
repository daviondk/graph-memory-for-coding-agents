"""Freeze next-read forecasts from completed tool outputs with the target hidden."""
from bisect import bisect_left
from collections import Counter
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
R70 = HERE.parent.parent / "graph_memory_round70"
sys.path.insert(0,str(R70/"pinned"))
from data import read, save


def unique(seq):
    return list(dict.fromkeys(seq))


def scores(groups, current, mode):
    totals = Counter()
    priority = {}
    for group in groups:
        votes = Counter()
        for time, paths in group:
            assert len(paths) == len(set(paths))
            w = Fraction(1, len(paths))
            for i, p in enumerate(paths):
                if p == current:
                    continue
                priority[p] = -time, i
                if mode == "cap":
                    votes[p] = max(votes[p], w)
                else:
                    votes[p] += w
        for p, vote in votes.items():
            totals[p] += vote / len(group) if mode == "mean" else vote
    return sorted(totals, key=lambda p: (-totals[p], priority[p]))


def forecast(done, searches):
    # done contains only successful completed reads in order of completion.
    current = done[-1][1]
    recent = unique(p for _, p in reversed(done) if p is not None and p != current)
    ends = [t for t, _ in done]
    groups = []
    prev = None
    for t, paths in searches[-16:]:
        key = bisect_left(ends, t)
        if not groups or key != prev:
            groups.append([])
        groups[-1].append((t, paths))
        prev = key
    reversed_groups = []
    flat = [row for group in groups for row in group]
    i = 0
    for group in reversed(groups):
        reversed_groups.append(flat[i:i+len(group)])
        i += len(group)
    raw = scores(groups, current, "sum")
    cap = scores(groups, current, "cap")
    mru_search = unique(p for _, ps in reversed(searches) for p in ps if p != current)
    orders = dict(raw=raw, cap=cap, reversed_cap=scores(reversed_groups, current, "cap"),
                  mean=scores(groups, current, "mean"), search_mru=mru_search, read_mru=recent,
                  read_first=unique(recent+mru_search), read_raw=unique(recent+raw), read_cap=unique(recent+cap))
    return dict(orders=orders, current=current, nontrivial=any(len(g)>1 for g in groups))


def replay(episode):
    # Each call address enters 'done' only when its successful result is observable.
    reads = episode["reads"]
    out = {}
    for step, _, _, _ in reads:
        if any(start < step and (end is None or step <= end) for start, end, _, _ in reads):
            out[str(step)] = dict(exclude="pending_read")
            continue
        done = sorted((end, p) for _, end, p, success in reads if success and end is not None and end < step)
        if not done or done[-1][1] is None:
            out[str(step)] = dict(exclude="no_prior_complete")
            continue
        searches = [(t, paths) for t, paths in episode["searches"] if t < step]
        out[str(step)] = forecast(done, searches)
    assert len(out) == len(reads)
    return out


def panels():
    archive = read(R70/"focus/streams.json.gz")
    for name in ("lite", "swe_agent"):
        episodes = {sid:dict(unit=v["unit"],repo=v["repo"],reads=[[s,e,p,True] for s,e,p,_ in v["rs"]],
                             searches=v["ss"]) for sid,v in archive[name].items()}
        yield name, episodes
    yield "external", external()


def external():
    from external_inputs import normalized
    return normalized()


if __name__ == "__main__":
    verify = "--verify" in sys.argv
    for name, bank in panels():
        output = {sid:replay(ep) for sid, ep in bank.items()}
        save(HERE/(name+".json.gz"), output, verify)
        print(name, sum(len(v) for v in output.values()))
