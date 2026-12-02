"""Issue proposals from completed ancestor observations; the predictor never receives the current action."""
from collections import Counter, defaultdict
from shared import HERE, PANEL, read, roster, save, sig, task
START = (frozenset(), frozenset(), None, None)


def advance(state, paths, action, aliases, python_files):
    seen, edited, anchor, origin = state
    if paths:
        seen = seen.union(aliases[p-1] for p in paths)
    if action:
        tool, p = action
        name = aliases[p-1]
        seen = seen.union([name])
        if tool == "read":
            if name in python_files:
                anchor, origin = name, "read"
            else:
                anchor, origin = None, "outside_source_scope"
        elif tool == "edit":
            edited = edited.union([name])
        else:
            raise ValueError(tool)
    return seen, edited, anchor, origin


def recommend(state, graph):
    seen, edited, anchor, origin = state
    empty = [None] * 4
    if not anchor:
        return [origin or "no_confirmed_read", None, 0, empty]
    if anchor in edited:
        return ["previously_edited", anchor, 0, empty]
    stub = graph.get(anchor)
    if not stub:
        return ["source_unavailable", anchor, 0, empty]
    rows = stub["candidates"]
    pool = [i for i, (p, *_) in enumerate(rows) if p not in seen]
    if not pool:
        return ["empty_pool", anchor, 0, empty]
    lex = max(pool, key=lambda i: rows[i][1])
    hash_choice = min(pool, key=lambda i: rows[i][0])
    imported = [i for i in pool if rows[i][2] is not None]
    main = min(imported, key=lambda i: (-rows[i][2],rows[i][3],i)) if imported else lex
    first = min(imported, key=lambda i: (rows[i][3],i)) if imported else lex
    status = "readable" if stub["ast"] else "syntax_unavailable"
    return [status, anchor, sum(1 << i for i in pool), [rows[i][0] for i in (main, lex, hash_choice, first)]]


def project(family, src, actions, names, graph, emit):
    aliases = names["alias"]
    python_files = set(names["python_reads"])
    available = names["trace_status"] == "ok"
    def current(j, i, state):
        row = recommend(state, graph) if available else ["trace_unavailable",None,0,[None]*4]
        emit(j, i, row)
    def update(state, search, feedback):
        return advance(state, search, feedback, aliases, python_files) if available else START
    if family == "moatless":
        kids = defaultdict(list)
        for n in src["nodes"]:
            kids[n["parent"]].append(n)
        def walk(parent, s):
            for n in kids[parent]:
                i = n["id"]
                current(0, i, s)
                walk(i, update(s, n["fs"], actions.get(str(i))))
        walk(None, START)
    else:
        fb = {(j,i):(k,p) for j,i,k,p in actions}
        for j, section in enumerate(src["sections"]):
            if not section["align"]:
                continue
            nodes = {n["id"]:n for n in section["nodes"]}
            state = START
            for pos, i in enumerate(section["first"]):
                n = nodes[i]
                assert n["fully_observed"]
                if pos:
                    assert n["parent"] == section["first"][pos-1]
                    current(j, i, state)
                state = update(state, n["fs"], fb.get((j,i)))


def main():
    permitted = {f:{r["id"] for r in rows} for f,rows in roster().items()}
    aliases = read(HERE / "aliases.json.gz")
    fixtures = read(HERE / "neighbours.json.gz")
    src, fb = (read(PANEL / (k+".json.gz")) for k in ("sources","actions"))
    records = {f:[] for f in permitted}
    original = read(PANEL / "predictions.json.gz")
    for f, sources in src.items():
        by_key = {(task(r["id"]),r["section"],r["node"]) for r in original[f] if r["id"] in permitted[f]}
        for s in sources:
            q = s["id"]
            if q not in permitted[f]:
                continue
            t = task(q)
            def emit(j,i,detail):
                records[f].append([t,j,i,*detail])
            project(f,s,fb[f][q],aliases[f][t],fixtures[t],emit)
        assert len(records[f]) == len(by_key) and {tuple(r[:3]) for r in records[f]} == by_key
    save(HERE / "predictions.json.gz", records)
    local = ("PROTOCOL_RU.md","collect.py","shared.py","imports.py","forecast.py","aliases.json.gz",
             "access.json","neighbours.json.gz","predictions.json.gz")
    prior = ("sources.json.gz","actions.json.gz","predictions.json.gz","roster.json.gz")
    save(HERE / "seal.json", dict(local={n:sig(HERE/n) for n in local}, legacy={n:sig(PANEL/n) for n in prior}))
    print({f:(len(rows),sum(r[-1][0] is not None for r in rows)) for f,rows in records.items()})


if __name__ == "__main__":
    main()
