"""Replay released anonymous sequences with a streaming index and a direct prefix audit."""
import gzip
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = ("recency", "frequency", "transition_count", "repeated_unique")
METRICS = ("hit1", "hit3", "mrr")
SEED = 640641


def online(sequence):
    if not sequence:
        return
    last, freq = {}, Counter()
    graph = defaultdict(Counter)
    for t, (current, target) in enumerate(zip(sequence, sequence[1:])):
        last[current] = t
        freq[current] += 1
        recent = sorted((p for p in last if p != current), key=last.__getitem__, reverse=True)
        common = sorted(recent, key=freq.__getitem__, reverse=True)
        edges = graph[current]
        by_edge = sorted(recent, key=edges.__getitem__, reverse=True)
        best = by_edge[0] if by_edge else None
        unique = best is not None and edges[best] >= 2 and (len(by_edge) == 1 or edges[by_edge[1]] < edges[best])
        promoted = [best] + [p for p in recent if p != best] if unique else recent
        ranked = [recent, common, by_edge, promoted]
        ranks = [r.index(target)+1 if target in last else 0 for r in ranked]
        yield dict(candidates=len(recent), repeat=target in last, edge=bool(edges), target_edge=edges[target] > 0,
                   trigger=unique, changed=promoted != recent, ranks=ranks)
        graph[current][target] += 1


def direct(prefix, target):
    current = prefix[-1]
    pool = set(prefix) - {current}
    last = {p:len(prefix) - prefix[::-1].index(p) for p in pool}
    counts = {p:sum(a == current and b == p for a, b in zip(prefix, prefix[1:])) for p in pool}
    rec = sorted(pool, key=lambda p:-last[p])
    freq = sorted(pool, key=lambda p:(-prefix.count(p), -last[p]))
    graph = sorted(pool, key=lambda p:(-counts[p], -last[p]))
    hi = max(counts.values(), default=0)
    winners = [p for p, n in counts.items() if n == hi and hi >= 2]
    single = winners + [p for p in rec if p not in winners] if len(winners) == 1 else rec
    return dict(candidates=len(pool), repeat=target in pool, edge=any(counts.values()), target_edge=counts.get(target, 0) > 0,
                trigger=len(winners)==1, changed=single != rec,
                ranks=[next((i for i, p in enumerate(ls, 1) if p == target), 0) for ls in (rec, freq, graph, single)])


def values(rank):
    return int(rank == 1), int(0 < rank <= 3), 1.0 / rank if rank else 0.0


def summarize(rows):
    n = len(rows)
    sums = {}
    for i, rule in enumerate(RULES):
        vals = list(zip(*(values(r["ranks"][i]) for r in rows)))
        sums[rule] = {m:sum(v) for m,v in zip(METRICS, vals)} if rows else dict.fromkeys(METRICS, 0)
    return dict(n=n, sums=sums, means={rule:{m:v/n if n else None for m,v in vs.items()} for rule,vs in sums.items()})


def percentile(values, p):
    s = sorted(values)
    i = p*(len(s)-1)
    j = int(i)
    return s[j] + (i-j)*(s[min(j+1,len(s)-1)]-s[j])


def evaluation(rows, active_repos):
    overall = summarize(rows)
    by_repo = {repo:summarize([r for r in rows if r["repo"] == repo]) for repo in active_repos}
    gen = random.Random(SEED)
    null = 0
    draws = []
    for _ in range(10000):
        counts = Counter(gen.choices(active_repos, k=len(active_repos)))
        n = sum(by_repo[repo]["n"] * k for repo,k in counts.items())
        if n:
            draws.append((counts,n))
        else:
            null += 1
    diffs = {}
    for rule in RULES[1:]:
        diffs[rule] = {}
        for m in METRICS:
            base = "recency"
            ds = {repo: s["sums"][rule][m]-s["sums"][base][m] for repo,s in by_repo.items()}
            empirical = [sum(ds[r]*c for r,c in counts.items())/n for counts,n in draws]
            diffs[rule][m] = dict(delta=sum(ds.values())/len(rows) if rows else None,
                                 ci=[percentile(empirical,.025),percentile(empirical,.975)] if empirical else None)
    return dict(n=overall["n"], means=overall["means"], deltas_vs_recency=diffs, by_repo=by_repo, empty_bootstraps=null)


def main():
    sequences = json.loads(gzip.decompress((HERE/"sequences.json.gz").read_bytes()))
    rows = []
    episode_lengths = Counter()
    for item in sequences:
        for i, segment in enumerate(item.get("episodes", [])):
            assert all(a != b for a,b in zip(segment, segment[1:]))
            episode_lengths[len(segment)] += 1
            for t, out in enumerate(online(segment)):
                assert out == direct(segment[:t+1], segment[t+1])
                rows.append(dict(session=item["session"], repo=item["repo"], episode=i, position=t, **out))
    filters = {k:sum(r[k] for r in rows) for k in ("repeat", "edge", "target_edge", "trigger", "changed")}
    filters["nonempty_pool"] = sum(r["candidates"]>0 for r in rows)
    # Resample observed repository clusters with at least one evaluable transition.
    active = sorted({r["repo"] for r in rows})
    scopes = dict(all=rows, repeat=[r for r in rows if r["repeat"]])
    result = dict(rules=RULES, seed=SEED, bootstraps=10000, source_sessions=len(sequences),
                  eligible_sessions=sum("episodes" in r for r in sequences), contributing_sessions=len({r["session"] for r in rows}),
                  contributing_repositories=len(active), episode_length_counts=dict(sorted(episode_lengths.items())),
                  sequence_prefix_audits=len(rows), coverage=filters,
                  scopes={k:evaluation(rows, active) for k,rows in scopes.items()})
    b = json.dumps(rows, separators=(",", ":"),sort_keys=True).encode()
    (HERE/"ranks.json.gz").write_bytes(gzip.compress(b, compresslevel=9, mtime=0))
    (HERE/"results.json").write_text(json.dumps(result, indent=2, sort_keys=True)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
