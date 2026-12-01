"""Paired, before-write evaluation on the archived R62 B requests."""
import argparse
from collections import Counter, defaultdict, deque
import gzip
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from statistics import fmean

HERE = Path(__file__).resolve().parent
PROTO = "63ddc9e40bc959034435daf4d6a593822fec1a492bb71c769698d8db1e8f25d7"
PANELS = {"panel": ("new", "new-frames.json.gz"),
          "confirmation": ("confirmation", "confirm-frames.json.gz")}
METHODS = ("graph", "freq32", "freq_all", "last_touch", "anchor8")
METRICS = ("recall", "hit", "rr")
ARMS = ("frontier", "threats")


def read(p):
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix == ".gz" else data)


def write(p, data):
    if p.suffix == ".gz":
        raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        p.write_bytes(gzip.compress(raw, mtime=0))
    else:
        p.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def fingerprint(p):
    return sha256(p.read_bytes()).hexdigest()


def summarize_query(predictions, visible, n_targets):
    matches = [i for i, (f, _) in enumerate(predictions, 1) if f in visible]
    return [len(matches) / n_targets, int(bool(matches)), 1.0 / matches[0] if matches else 0.0]


def rank_digest(rows):
    h = sha256()
    for row in rows:
        h.update(json.dumps(row["ranks"]["graph"], separators=(",", ":")).encode() + b"\n")
    return h.hexdigest()


def evaluate(stream):
    fence = sum(2 <= len(names) <= 64 for _, names in stream) // 2
    paths, changed = {}, 0
    pair = defaultdict(Counter)
    last8 = defaultdict(lambda: deque(maxlen=8))
    global_frequency = Counter()
    last = {}
    recent = deque(maxlen=32)
    rows = []
    for step, (sha, paths_now) in enumerate(stream):
        names = paths_now if len(paths_now) <= 64 else []
        if step >= 64 and len(names) >= 2 and changed >= fence:
            name = names[int(sha, 16) % len(names)]
            anchor = paths.get(name, -1)
            eligible = [f for f in range(len(paths)) if f != anchor]
            freq = Counter(f for current in recent for f in current)
            local = Counter(f for event in last8.get(anchor, []) for f in event)
            scores = {"graph": pair.get(anchor, {}), "freq32": freq, "freq_all": global_frequency,
                      "last_touch": last, "anchor8": local}
            predictions = {}
            for method, weights in scores.items():
                ordered = sorted(eligible, key=lambda f: (-weights.get(f, 0), -freq[f], f))[:8]
                predictions[method] = [[f, weights.get(f, 0)] for f in ordered]
            targets = [p for p in names if p != name]
            seen = [paths[p] for p in targets if p in paths]
            # All targets, including unseen files, count in the denominator.
            metrics = {m: summarize_query(r, set(seen), len(targets))
                       for m, r in predictions.items()}
            rows.append(dict(step=step, sha=sha, prefix=changed, ncols=len(paths), pool=len(eligible),
                             anchor=name, anchor_id=anchor, targets=targets, visible=seen,
                             ranks=predictions, metrics=metrics, ceiling=min(8, len(seen))/len(targets)))
        members = [paths.setdefault(p, len(paths)) for p in names]
        recent.append(members)
        global_frequency.update(members)
        for f in members:
            last[f] = step
            last8[f].append(members)
            if len(members) >= 2:
                pair[f].update(members)
        changed += int(len(members) >= 2)
    return dict(paths=list(paths), rows=rows)


def metrics(rows):
    n = len(rows)
    unseen = sum(len(r["targets"]) - len(r["visible"]) for r in rows)
    return dict(n=n, targets=sum(len(r["targets"]) for r in rows), unseen=unseen,
                unseen_anchor=sum(r["anchor_id"] < 0 for r in rows),
                positive_anchor=sum(any(score for _, score in r["ranks"]["graph"]) for r in rows),
                ceiling=fmean(r["ceiling"] for r in rows) if n else None,
                methods={m:{v: fmean(r["metrics"][m][j] for r in rows) if n else None
                            for j,v in enumerate(METRICS)} for m in METHODS})


def percentile(sorted_values, p):
    x = p*(len(sorted_values)-1)
    lo = int(x)
    return sorted_values[lo] + (x-lo)*(sorted_values[min(lo+1, len(sorted_values)-1)]-sorted_values[lo])


def compare(repos, pooled):
    out = {}
    sampled = [r for r in repos.values() if r["n"]]
    for cmp in ("freq32","anchor8"):
        d = [r["methods"]["graph"]["recall"] - r["methods"][cmp]["recall"] for r in sampled]
        rng = Random(62017)
        boots = sorted(fmean(rng.choices(d, k=len(d))) for _ in range(10000))
        out[cmp] = dict(query=pooled["methods"]["graph"]["recall"]-pooled["methods"][cmp]["recall"],
                        project=fmean(d), win=sum(p>0 for p in d), tie=sum(p==0 for p in d),
                        loss=sum(p<0 for p in d), project_boot95=[percentile(boots,p) for p in (.025,.975)])
    return out


def aggregates(repos):
    out = {}
    for panel in [*PANELS, "all"]:
        subset = {r:data for r,data in repos.items() if panel=="all" or data["panel"]==panel}
        projects = {r:metrics(data["rows"]) for r,data in subset.items()}
        pooled = metrics([row for data in subset.values() for row in data["rows"]])
        means = {m:{k:fmean(s["methods"][m][k] for s in projects.values() if s["n"])
                    for k in METRICS} for m in METHODS}
        out[panel] = dict(projects=projects, pooled=pooled, equal_projects=means, paired=compare(projects,pooled))
    return out


def run():
    assert sha256((HERE/"PROTOCOL_RU.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTO
    studies, sources = {}, {}
    for panel,(group,frames) in PANELS.items():
        events = HERE.parent/panel/"events.json.gz"
        saved = HERE.parent/"point_refill"/frames
        physical = read(saved)["cases"]
        sources[panel] = dict(events=fingerprint(events), frames=fingerprint(saved))
        for repo,stream in read(events).items():
            data = evaluate(stream)
            rows = data["rows"]
            h = rank_digest(rows)
            for arm in ARMS:
                ref = physical[f"{group}/1024/12/{arm}/{repo}"]
                assert ref["rank_sha"] == h
                assert [(r["prefix"],r["anchor_id"]) for r in rows] == [(r[0],r[1]) for r in ref["rows"]]
            assert repo not in studies
            studies[repo] = dict(panel=panel, head=stream[-1][0], rank_sha=h, **data)
    return dict(protocol=PROTO, sources=sources, repositories=studies)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    raw=run()
    stats=aggregates(raw["repositories"])
    for name,obj in (("predictions.json.gz",raw),("results.json",stats)):
        if args.verify:
            assert read(HERE/name)==obj
        else:
            write(HERE/name,obj)
    print({p:g["pooled"]["n"] for p,g in stats.items()})
