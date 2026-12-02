"""Label-free release: query-local word ids, ordered aligned endpoint lists and archived ranks."""
import csv
import gzip
import json
import math
from collections import Counter
from common import ARCHIVE, DATA, EXP, FIELDS, HERE, OLD, pins, read, save, sha
from graph import observations, terms


def scores(edge, leftdf, rightdf):
    def score(pairs):
        best = 0.0
        for lefts, rights in pairs:
            for a in lefts:
                for b in rights:
                    if a != b:
                        best = max(best, math.log(301/(leftdf[a]+1)) * math.log(301/(rightdf[b]+1)))
        return best
    ls = [v[0] for v in edge]
    rs = [v[1] for v in edge]
    cs = [v[2] for v in edge]
    return dict(linked=score(zip(ls, rs)), rewired=score(zip(ls, rs[1:] + rs[:1])),
                flattened=score([(set().union(*ls), set().union(*rs))]), matched_success=score(zip(ls, cs)))


def apply(order, values):
    five = order[:5]
    best = max(values[d] for d in five)
    hits = [d for d in five if values[d] == best]
    if best and len(hits) == 1:
        return hits + [d for d in order if d not in hits]
    return order[:]


def replay(projected):
    rows = []
    for p in projected:
        baseline = p["baseline"]
        fields = {d: scores(e, p["leftdf"], p["rightdf"]) for d, e in p["edges"].items()}
        orders = {"fusion": baseline}
        if p["reader"]:
            orders["qwen"] = [p["reader"]] + [d for d in baseline if d != p["reader"]]
        for name, order in list(orders.items()):
            for f in FIELDS:
                orders[name + "_" + f] = apply(order, {d: fields[d][f] for d in fields})
        rows.append(dict(target=p["target"], repo=p["repo"], panel=p["panel"], arms=orders, scores=fields))
    return rows


def main():
    oldfile = OLD / "inputs.json.gz"
    screenedfile = EXP / "graph_memory_round70/benchmark/overlaps.json.gz"
    seqfile = EXP / "graph_memory_round64/trace_read/sequences.json.gz"
    qfile = ARCHIVE / "queries.json"
    mapfile = ARCHIVE / "evaluation_library.csv"
    lib = {x["trace_key"] for x in csv.DictReader(mapfile.read_text(encoding="utf-8-sig").splitlines())}
    hist = {r["session"]: r for r in read(seqfile)}
    known = read(EXP / "graph_memory_round70/benchmark/source.json")["sha256"]
    assert sha(seqfile.read_bytes()) == read(EXP / "graph_memory_round64/trace_read/inputs.json")["episodes_sha256"]
    assert sha(oldfile.read_bytes()) == known["experiments/graph_memory_round60/benchmark/inputs.json.gz"]
    assert sha(qfile.read_bytes()) == known["archive/sota_round/swe_context/queries.json"]
    assert sha(mapfile.read_bytes()) == known["archive/sota_round/swe_context/evaluation_library.csv"]
    assert sha(screenedfile.read_bytes()) == read(screenedfile.parent/"prediction-seal.json")[screenedfile.name]
    trace_pins = {}
    stats = Counter()
    bydoc = {}
    ldf, rdf = Counter(), Counter()
    for doc in sorted(lib):
        ref = hist[sha(("trace-v1/" + doc).encode())[:16]]
        if ref.get("excluded"):
            stats["excluded_histories"] += 1
            bydoc[doc] = []
            continue
        raw = (DATA / "traces" / (doc + ".jsonl")).read_bytes()
        trace_pins[doc] = sha(raw)
        assert trace_pins[doc] == ref["sha256"]
        before = stats["individual_links"]
        edges = observations(raw, stats)
        if edges:
            stats["docs_with_edge"] += 1
            stats["docs_with_multiple_edges"] += len(edges) > 1
            stats["docs_rewiring_distinct_rights"] += len({frozenset(x[1]) for x in edges}) > 1
        bydoc[doc] = edges
        ldf.update(set().union(*(e[0] for e in edges)))
        rdf.update(set().union(*(e[1] | e[2] for e in edges)))
    base, q = read(oldfile), read(qfile)
    screen = {r["target"]: r for r in read(screenedfile)}
    assert len(base) == len(q) == 357 and len(lib) == 300
    proj = []
    for i, row in enumerate(base):
        assert q[i]["ordinal"] == i
        prev = screen[row["task"]]
        ranking = row["ranks"]["fusion"]
        assert len(set(ranking)) == len(ranking) == 10 and set(ranking) <= lib
        short = ranking[:5]
        reader = row["readers"]["full"][0] if i < 99 else None
        if reader:
            assert reader in short and prev["reader"] == reader
        qt = sorted(terms(q[i]["query"])) if prev["allowed"] else []
        dl = [ldf[t] for t in qt]
        dr = [rdf[t] for t in qt]
        l = {t: j for j,t in enumerate(qt) if 0 < dl[j] <= 75}
        r = {t: j for j,t in enumerate(qt) if 0 < dr[j] <= 75}
        def ids(ts, dictionary):
            return sorted(dictionary[t] for t in ts & dictionary.keys())
        edges = {d: [[ids(a, l), ids(b, r), ids(c, r)] for a,b,c in bydoc[d]] for d in short}
        proj.append(dict(target=row["task"], repo=row["repo"], panel="lite" if i < 99 else "extension",
                         baseline=ranking,reader=reader,allowed=prev["allowed"],leftdf=dl,rightdf=dr,edges=edges,
                         earlier=prev.get("earlier", {})))
    save(HERE / "projection.json.gz", proj)
    save(HERE / "predictions.json.gz", replay(proj))
    save(HERE / "inputs.json", dict(sources={p.name: sha(p.read_bytes()) for p in (seqfile, oldfile, qfile, mapfile, screenedfile)},
                                    traces=trace_pins,stats=stats,library=len(lib),vocabulary=[len(ldf),len(rdf)],
                                    historical_documents={d:len(v) for d,v in bydoc.items()}))
    save(HERE / "prediction-seal.json", pins(["projection.json.gz","predictions.json.gz","inputs.json","forecast.py","common.py","graph.py","PROTOCOL_RU.md"]))


if __name__ == "__main__":
    main()
