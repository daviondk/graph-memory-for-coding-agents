"""Recover the client view immediately before a recorded 1 KiB, width-12 query."""
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "point_audit"))
from check import History, Shadow, read


def snapshots(repo, stream, rows):
    graph = History()
    cache = Shadow(1024, 12, "threats")
    fence = sum(2 <= len(p) <= 64 for _, p in stream) // 2
    query_index = 0
    for t, (sha, paths) in enumerate(stream):
        names = paths if len(paths) <= 64 else []
        if len(graph.bodies) >= fence and t >= 64 and len(names) >= 2:
            anchor = graph.by_name.get(names[int(sha, 16) % len(names)], -1)
            priority = Counter(i for ids in graph.recent for i in ids)
            gold = graph.sorted_rank(anchor, graph.edges[anchor], priority)
            row = rows[query_index]
            entry = cache.order.get(anchor)
            if entry is not None and entry.bound > 0:
                known, changed = entry.view(graph.edges[anchor])
                if changed:
                    weakest, cutoff = graph.sorted_rank(anchor, known, priority)[-1]
                    candidates = [i for i in changed if (entry.bound + changed[i], priority[i], -i) >
                                  (cutoff, priority[weakest], -weakest)]
                    switch = sorted(i for i in changed if entry.bound + changed[i] == cutoff and i != weakest)
                    new = [i for i, _ in gold if i not in known]
                    yield graph, dict(repo=repo, sha=sha, sequence=t, query=query_index, prefix=row[0],
                                      anchor=anchor, bound=entry.bound, known=known, changed=changed,
                                      names=sorted(graph.by_name,key=graph.by_name.get),
                                      priority=[priority[i] for i in range(len(graph.by_name))],
                                      observed=dict(reason=row[2], request=row[3], reply=row[4], cache_bytes=row[5]),
                                      candidates=candidates, switch=switch, new=new)
            cache.inspect(graph, anchor, priority, gold, row)
            query_index += 1
        ids = graph.advance(names)
        cache.write(graph, ids)
    assert query_index == len(rows)


def iterate():
    r = read(HERE.parent / "point_refill/new-frames.json.gz")["cases"]
    for repo, stream in read(HERE.parent / "panel/events.json.gz").items():
        yield from snapshots(repo, stream, r["new/1024/12/threats/"+repo]["rows"])
