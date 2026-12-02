"""Replay observable events and verify each recommendation against its strict time prefix."""
import argparse
from collections import defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
SOURCES = {"3": EXP/"graph_memory_round71/next_read_external",
           "4": EXP/"graph_memory_round71/next_read_replication"}
METHODS = ("Last", "MRU", "Vote", "LastError", "MRUInRow", "Correction")


def load(p):
    b = p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix == ".gz" else b)


def save(p, obj, verify):
    b = (json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",",":"))+"\n").encode()
    if verify:
        assert (gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes()) == b, p
    else:
        p.write_bytes(gzip.compress(b, mtime=0) if p.suffix==".gz" else b)


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


class Online:
    def __init__(self):
        self.searches = []
        self.feedback = []
        self.votes = defaultdict(Fraction)
        self.latest = {}

    def search_result(self, at, paths):
        assert paths and len(set(paths)) == len(paths)
        self.searches.append(paths)
        for rank, p in enumerate(paths):
            self.votes[p] += Fraction(1,len(paths))
            self.latest[p] = (at, -rank)

    def query(self):
        current = self.searches[-1] if self.searches else []
        key = current[0] if current else None
        last_read = self.feedback[-1][1] if self.feedback else None
        order = list(dict.fromkeys([p for s in reversed(self.searches) for p in s] +
                                   [p for _,p in reversed(self.feedback)]))
        first = order[0] if order else None
        head = dict.fromkeys(METHODS, first)
        if last_read is not None:
            head["MRU"] = last_read
            prev_key, _ = self.feedback[-1]
            if prev_key is not None and prev_key != last_read:
                head["LastError"] = last_read
            if last_read in current:
                head["MRUInRow"] = last_read
        reason = "no_search"
        if current:
            head["Vote"] = max(self.votes, key=lambda p:(self.votes[p],self.latest[p]))
            reason = "no_recent_match"
            for prior, target in reversed(self.feedback[-3:]):
                if key != prior:
                    continue
                if target == key:
                    reason = "confirmed_head"
                elif target not in current:
                    reason = "outside_current_result"
                else:
                    reason = "corrected"
                    head["Correction"] = target
                break
        rankings = {m: ([p] + [v for v in order if v != p])[:3] if p is not None else []
                    for m,p in head.items()}
        assert all(len(a)==min(3,len(order)) and len(set(a))==len(a) for a in rankings.values())
        return key, dict(searches=len(self.searches), completed_reads=len(self.feedback), pool=sorted(order),
                         reason=reason, list_width=len(current), rank=rankings)


def timeline(episode):
    # Read starts are deliberately stripped of the requested path, status, and end time.
    events = [(start,0,"start",start) for start,_,_,_ in episode["reads"]]
    events += [(end,1,"search",paths) for _,end,_,paths in episode["search"]]
    events += [(end,1,"receipt",(start,path)) for start,end,ok,path in episode["reads"]
               if end is not None and ok and path is not None]
    assert len({(t,kind) for t,_,kind,_ in events}) == len(events)
    return sorted(events, key=lambda e:(e[0], e[1], e[2]))


def replay(episode):
    engine, pending, predictions = Online(), {}, {}
    for t,_,kind,value in timeline(episode):
        if kind == "start":
            key, row = engine.query()
            pending[value] = key
            predictions[value] = row
        elif kind == "search":
            engine.search_result(t,value)
        else:
            start,p = value
            assert start < t and start in pending
            engine.feedback.append((pending[start], p))
    return predictions


def strict_prefix_check(episode, start, actual):
    # Independent random-access construction from events strictly before this one.
    search = [(end, paths) for _,end,_,paths in episode["search"] if end < start]
    prev = sorted((end, t, p) for t,end,ok,p in episode["reads"]
                  if ok and end is not None and end < start and p is not None)
    assert search==sorted(search) and len(search)==actual["searches"] and len(prev)==actual["completed_reads"]
    row = search[-1][1] if search else []
    seen = {}
    for end,paths in search:
        for i,p in enumerate(paths):
            seen[p] = (1,end,-i)
    for end,_,p in prev:
        if p not in seen or seen[p][0] == 0:
            seen[p] = (0,end,0)
    order = sorted(seen, key=seen.get, reverse=True)
    assert sorted(order)==actual["pool"] and len(row)==actual["list_width"]
    first = order[0] if order else None
    picks = dict.fromkeys(METHODS, first)
    def observed_head(t):
        return next((paths[0] for end,paths in reversed(search) if end < t), None)
    if prev:
        _,t,p = prev[-1]
        picks["MRU"] = p
        if p in row:
            picks["MRUInRow"] = p
        if observed_head(t) not in (None,p):
            picks["LastError"] = p
    if row:
        stats = {p:(sum((Fraction(1,len(s)) for _,s in search if p in s),Fraction()),
                    max((end,-s.index(p)) for end,s in search if p in s))
                 for p in set(p for _,s in search for p in s)}
        picks["Vote"] = max(stats,key=stats.get)
        back = [p for _,t,p in prev[-3:] if observed_head(t)==row[0]]
        if back and back[-1] in row:
            picks["Correction"] = back[-1]
    for m,p in picks.items():
        expected = list(dict.fromkeys([p]+order))[:3] if order else []
        assert actual["rank"][m]==expected


def forecast(verify):
    panels = {}
    inputs = []
    for run,d in SOURCES.items():
        meta = load(d/"source.json")
        assert sha(d/"episodes.json.gz")==meta["files"]["episodes.json.gz"]
        inputs.extend([d/"source.json", d/"episodes.json.gz"])
        panel = {}
        for sid,episode in sorted(load(d/"episodes.json.gz").items()):
            preds = replay(episode)
            for t,row in preds.items():
                strict_prefix_check(episode,t,row)
            panel[sid] = dict(task=episode["task"],project=episode["project"],calls=preds)
        assert len(panel)==meta["included"]
        panels[run] = panel
    output = HERE/"predictions.json.gz"
    save(output,panels,verify)
    files = inputs+[HERE/"PROTOCOL_RU.md", HERE/"predict.py", output]
    save(HERE/"seal.json",{p.relative_to(EXP).as_posix():sha(p) for p in files},verify)
    print("All call-start forecasts:", {k:sum(len(v["calls"]) for v in d.values()) for k,d in panels.items()})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    forecast(cli.parse_args().verify)
