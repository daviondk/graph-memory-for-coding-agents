"""Evaluate already sealed routes against a literal historical join and real SQLite."""
import argparse
from collections import Counter, defaultdict
import hashlib
import numpy as np

from routes import Client, EXTRA, HERE, MODES, compact, inputs, load, previous, seal, store, wide
from server import Server


def compatible_index(client, i):
    """Unaudited scratch for all-source diagnostics only, outside the routed implementations."""
    d = client.widths[i]
    code = client.codes[i]
    if client.mode == "Fused" or (client.mode == "Adaptive" and d > 5):
        return None
    if client.mode in EXTRA:
        t, tags, _ = wide.inspect(code, d, EXTRA[client.mode])
        return [(wide.tc.mask(t), set(tags))]
    if client.mode == "Adaptive":
        t, tags = wide.tc.read_tags("Adaptive", code)
        return [(wide.tc.mask(t), set(tags))]
    widths, tags = previous.uniform_tags(code, d)
    parts = defaultdict(set)
    for t, tag in zip(widths, tags):
        parts[wide.tc.mask(t)].add(tag)
    return list(parts.items())


def replay(rows, frozen=None, computed=False):
    packed = {m: Server(m) for m in MODES}
    serving = {m: Server(m, True) for m in MODES} if computed else {}
    clients = {m: Client(m) for m in MODES}
    metrics = {m: Counter() for m in MODES}
    widths = {m: defaultdict(Counter) for m in MODES}
    tags = {m: {} for m in MODES}
    hist = []
    demand = Counter()
    try:
        for i, (words, reads) in enumerate(rows):
            assert len(set(words)) == len(words)
            hist.append(words)
            d = len(words)
            for m, c in clients.items():
                replies = c.write(words, replies=True)
                packed[m].write(i, words, replies)
                if computed:
                    serving[m].write(i, words, ())
                metrics[m].update(sources=1, mentions=d, client_bytes=len(c.codes[i]))
                rec = widths[m][d]
                rec.update(sources=1, client_bytes=len(c.codes[i]))
                if d > 4:
                    tags[m][i] = compatible_index(c, i)
                    if m in EXTRA:
                        cap = wide.budget(d, EXTRA[m])
                        assert max(map(len, replies)) <= cap
                        rec["max_prepared_bytes"] = max(rec["max_prepared_bytes"], max(map(len, replies)))
                        rec["budget_bytes"] = cap
            if frozen is not None:
                assert frozen[i][0] == d and len(frozen[i][1]) == len(reads)
            for j, (step, q) in enumerate(reads):
                expected = [(k, w) for k, w in enumerate(hist) if q in w]
                gold_keys = {k for k, w in expected}
                caller = sum(8 + (52*len(w)+7)//8 for k,w in expected)
                demand.update(reads=1, answer_rows=len(expected), empty=not expected, multiple=len(expected)>1,
                              old_only=bool(expected) and expected[-1][0]!=i, caller_bytes=caller)
                mask = 0
                for bit, m in enumerate(MODES):
                    c, meter = clients[m], metrics[m]
                    route, cost = c.route(q)
                    mask |= int(route) << bit
                    meter.update(cost)
                    found = c.local(q, meter)
                    ret = packed[m].query(q) if route else []
                    if computed and route:
                        assert serving[m].query(q) == ret, (i,step,m,"computed disagrees with pooled")
                    for k, groups in tags[m].items():
                        w = widths[m][len(hist[k])]
                        compatible = groups is None or any((q & msk) in vals for msk, vals in groups)
                        assert k not in gold_keys or compatible
                        w.update(opportunities=1, matches=k in gold_keys, candidate=compatible,
                                 false_candidate=compatible and k not in gold_keys)
                    byte_count = key_count = 0
                    assert [key for key, blob in ret] == sorted({key for key, blob in ret})
                    for key, blob in ret:
                        assert type(key) is bytes and len(key)==8 and type(blob) is bytes
                        k = int.from_bytes(key,"big")
                        assert k <= i and k not in found
                        found[k] = c.decode(k,q,blob)
                        ds = len(hist[k])
                        w = widths[m][ds]
                        w.update(return_rows=1, return_bytes=len(blob))
                        w["max_return_bytes"] = max(w["max_return_bytes"], len(blob))
                        byte_count += len(blob)
                        key_count += len(key)
                    assert sorted(found.items()) == expected, (i,step,m)
                    meter.update(reads=1, sql=route, empty_sql=route and not ret, rows=len(ret), blob_bytes=byte_count,
                                 source_keys=key_count, frames=16*route, modeled_bytes=16*route+key_count+byte_count,
                                 local_rows=len(found)-len(ret))
                if frozen is not None:
                    assert frozen[i][1][j] == [step,mask]
        result = {}
        for m, met in metrics.items():
            pooled = packed[m].finish()
            assert pooled.get("selects",0) == met["sql"]
            data = dict(metrics=dict(met), widths={str(k):dict(v) for k,v in widths[m].items()}, pooled=pooled)
            if computed:
                data["computed"] = serving[m].finish()
                assert data["computed"].get("selects",0)==met["sql"]
            result[m] = data
    finally:
        for db in list(packed.values()) + list(serving.values()):
            db.db.close()
    return dict(demand=dict(demand), modes=result)


def totals(tasks):
    data = {}
    for m in MODES:
        summed = {}
        for field in ("metrics","pooled","computed"):
            if field in tasks[0]["modes"][m]:
                summed[field] = dict(sum((Counter(r["modes"][m][field]) for r in tasks),Counter()))
        by_width = defaultdict(Counter)
        for r in tasks:
            for d, field in r["modes"][m]["widths"].items():
                for k,v in field.items():
                    if k.startswith("max_") or k=="budget_bytes":
                        by_width[d][k] = max(by_width[d][k],v)
                    else:
                        by_width[d][k] += v
        summed["widths"] = {d:dict(v) for d,v in by_width.items()}
        data[m] = summed
    return data


def summary(tasks):
    demand = sum((Counter(r["demand"]) for r in tasks), Counter())
    active = [r for r in tasks if r["demand"].get("reads",0)]
    projects = sorted({r["project"] for r in active})
    ids = np.array([projects.index(r["project"]) for r in active])
    rng = np.random.default_rng(840625)
    sample = rng.integers(len(projects), size=(10000,len(projects)))
    counts = np.bincount(ids)[sample].sum(axis=1)
    contrasts = {}
    macros = {}
    for field in ("modeled_bytes","sql"):
        rates = {m: np.array([r["modes"][m]["metrics"].get(field,0)/r["demand"]["reads"] for r in active])
                 for m in MODES}
        macros[field] = {m:float(z.mean()) for m,z in rates.items()}
        for name in MODES:
            if name == "PlusByte":
                continue
            diff = rates["PlusByte"] - rates[name]
            sums = np.bincount(ids, weights=diff)
            sims = sums[sample].sum(axis=1)/counts
            contrasts.setdefault("PlusByte-"+name,{})[field] = dict(mean=float(diff.mean()),
               ci=list(np.quantile(sims,[.025,.975])),lower=int(sum(diff<0)),ties=int(sum(diff==0)),
               higher=int(sum(diff>0)))
    return dict(sessions=len(tasks),tasks=len(active),projects=len(projects),demand=dict(demand),modes=totals(tasks),
                contrasts=contrasts,macro=macros)


def grade():
    assert seal() == load("seal.json")
    frozen = load("forecasts.json.gz")
    ledger = {}
    for panel,sid,task,project,rows in inputs():
        k = panel+"/"+sid
        t,p,h,records = frozen[k]
        assert (t,p,h) == (task,project,hashlib.sha256(compact(rows)).hexdigest()) and len(records)==len(rows)
        ledger[k] = dict(task=task,project=project,**replay(rows,records,panel=="Cursor3"))
    assert set(ledger) == set(frozen)
    panels = sorted({k.split("/")[0] for k in ledger})
    results = {}
    for panel in panels:
        tasks = [r for k,r in sorted(ledger.items()) if k.startswith(panel+"/")]
        assert len({r["task"] for r in tasks}) == len(tasks)
        results[panel] = summary(tasks)
    return ledger,results


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    ledger,results = grade()
    store("ledger.json.gz",ledger,args.verify)
    store("results.json.gz",results,args.verify)
    print(results["Cursor3"]["contrasts"]["PlusByte-UniformParts"]["modeled_bytes"])

