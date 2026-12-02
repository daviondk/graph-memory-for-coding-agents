"""Reconstruct strict-prefix plans, verify exact top-three sets and score paired page traffic."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations, permutations
from math import factorial
from random import Random
from statistics import mean

from predict_ablation import HERE, Input, bucket, decode_order, decode_page, encode, encode_order, fetch, forecasts, plan_at_write, save, transitions
from grade import truth
from study import quantile


def visible_keys(saved, omitted, loaded):
    seen = defaultdict(Fraction)
    latest = {}
    for entries, filtered in ((saved, False), (omitted, True)):
        for i, (width, paths) in entries:
            for pos, path in enumerate(paths):
                if filtered and bucket(path) not in loaded:
                    continue
                seen[path] += Fraction(1, width)
                latest[path] = max((i, -pos), latest.get(path, (-1, 0)))
    return {p: (v, latest[p]) for p, v in seen.items()}


def reference_state(saved, omitted, loaded, maxima):
    live = visible_keys(saved, omitted, set(loaded))
    selected = sorted(live, key=live.get, reverse=True)[:3]
    unseen = {b: m for b, m in maxima.items() if b not in loaded}
    outsiders = [p for p in live if p not in selected]
    bounds = {b: m + max((live[p][0] for p in outsiders if bucket(p)==b), default=0)
              for b, m in unseen.items()}
    priority = sorted(bounds, key=lambda b: (-bounds[b], b))
    done = not unseen
    if len(selected) == 3 and unseen:
        done = all(live[p][0] > max(unseen.values()) for p in selected)
        for p in selected:
            for rival in outsiders:
                upper = live[rival][0] + unseen.get(bucket(rival), 0)
                if live[p][0] < upper or (live[p][0] == upper and
                   (bucket(p) in unseen or bucket(rival) in unseen or live[p][1] <= live[rival][1])):
                    done = False
    return selected, priority, done


def permutation_index(order):
    remain = sorted(order)
    code = 0
    for block in order:
        code += remain.index(block) * factorial(len(remain) - 1)
        remain.remove(block)
    return code


def verify_case(row, saved, omitted, new_event):
    residual = visible_keys([], omitted, set(range(4)))
    header, pages = encode(residual)
    assert row["header"] == len(header) and row["sizes"] == list(map(len,pages))
    assert residual == {p:v for page in pages if page for p,v in decode_page(page).items()}
    blocks = [i for i,p in enumerate(pages) if p]
    maxima = {b:max(v[0] for p,v in residual.items() if bucket(p)==b) for b in blocks}
    old = []
    while len(old) < len(blocks):
        old.append(reference_state(saved, omitted, old, maxima)[1][0])
    assert row["write_order"] == old
    encoded = bytes.fromhex(row["sidecar"])
    assert encoded == (bytes([permutation_index(old)]) if len(old) >= 2 else b"")
    updated = [*saved, new_event]
    frozen = reference_state(updated, omitted, [], maxima)[1]
    assert frozen == row["frozen_order"]
    expected = truth([*updated, *omitted])
    for arm, result in row["arms"].items():
        loaded = []
        while True:
            tentative, adaptive, done = reference_state(updated, omitted, loaded, maxima)
            if done:
                break
            order = {"Threat":adaptive, "OfflineOrder":old, "FrozenNew":frozen}[arm]
            loaded.append(next(b for b in order if b not in loaded))
        assert loaded == result["pages"]
        assert sum(len(pages[i]) for i in loaded) == result["bytes"]
        assert tentative == result["top"] and set(tentative) == set(expected)


def fixtures():
    for n in range(5):
        for slots in combinations(range(4), n):
            for order in permutations(slots):
                code = encode_order(order)
                assert decode_order(code, slots) == list(order)
                assert code == (bytes([permutation_index(order)]) if n >= 2 else b"")
    paths = {}
    for p in range(256):
        paths.setdefault(bucket(p),p)
    assert len(paths) == 4
    for n in (0,1,4):
        omitted = [(i,(1,[paths[i]])) for i in range(n)]
        header, pages = encode(visible_keys([], omitted, set(range(4))))
        saved = [(n,(1,[paths[0]]))]
        writer = Input(header,pages)
        sidecar = plan_at_write(saved, writer)
        assert set(writer.loaded) == set(range(n))
        # Two different appends are served using the same serialized writer output.
        from predict_ablation import fixed_query
        order = decode_order(sidecar, writer.loaded)
        for later in (paths[1],paths[3]):
            updated = [*saved,(n+1,(1,[later]))]
            result = fixed_query(visible_keys(updated,[],set()), Input(header,pages), order)
            assert set(result["top"]) == set(truth([*updated,*omitted]))


PAIRS = (("Threat","OfflineOrder"),("Threat","OfflineCharged"),("Threat","OfflineLazy"),
         ("FrozenNew","OfflineOrder"),("Threat","FrozenNew"))


def expense(row, name):
    arm = row["arms"][name if name in row["arms"] else "OfflineOrder"]
    fee = len(bytes.fromhex(row["sidecar"])) if (name == "OfflineCharged" or
                                                 (name == "OfflineLazy" and arm["pages"])) else 0
    return arm, fee, row["header"] + arm["bytes"] + fee


def comparisons(rows, by_task):
    out = {}
    for left,right in PAIRS:
        name = f"{left}-{right}"
        tasks = defaultdict(list)
        counters = Counter()
        for row in rows:
            a,_,av = expense(row,left)
            b,_,bv = expense(row,right)
            diff = av-bv
            tasks[row["task"]].append(diff)
            counters.update(dict(order=a["pages"]!=b["pages"], first=a["pages"][:1]!=b["pages"][:1],
                                 fewer=diff<0, more=diff>0, equal=diff==0))
        task_deltas = []
        for task, entries in sorted(tasks.items()):
            delta = mean(entries)
            task_deltas.append(delta)
            by_task.setdefault(task, dict(n=len(entries),delta={} ))["delta"][name] = delta
        rng = Random(811721)
        samples = sorted(mean(rng.choices(task_deltas, k=len(task_deltas))) for _ in range(10000))
        out[name] = dict(delta=mean(task_deltas), ci=[quantile(samples,.025),quantile(samples,.975)],
                         tasks_less=sum(d<0 for d in task_deltas), tasks_more=sum(d>0 for d in task_deltas),
                         tasks_equal=sum(d==0 for d in task_deltas), query=dict(counters))
    return out


def summarize(rows):
    summary, task_rows = {}, {}
    for run in ("3","4"):
        batch = [r for r in rows.values() if r["run"]==run]
        tasks = {}
        pair = comparisons(batch,tasks)
        methods = {}
        for name in ("Threat","OfflineOrder","OfflineCharged","OfflineLazy","FrozenNew"):
            total = Counter()
            for row in batch:
                arm, side, traffic = expense(row,name)
                total.update(dict(bytes=traffic, payload=arm["bytes"], header=row["header"], side=side,
                                  reads=len(arm["pages"]), immediate=not arm["pages"]))
            methods[name] = dict(total)
        writer = dict(full_payload=sum(sum(r["sizes"]) for r in batch),
                      full_reads=sum(len(r["write_order"]) for r in batch),
                      headers=sum(r["header"] for r in batch),
                      side_stored=sum(len(bytes.fromhex(r["sidecar"])) for r in batch))
        writer["input_bytes"] = writer["full_payload"]+writer["headers"]
        summary[run] = dict(n=len(batch), tasks=len(tasks), methods=methods, pairs=pair, writer=writer,
                            full_order_disagrees=sum(r["write_order"]!=r["frozen_order"] for r in batch))
        task_rows[run] = tasks
    return summary, task_rows


def run(verify):
    fixtures()
    rows = fetch(HERE/"predictions.json.gz")
    assert forecasts() == rows
    visited = set()
    for uid,run,task,saved,omitted,_,new in transitions():
        assert uid not in visited and rows[uid]["run"] == run and rows[uid]["task"] == task
        visited.add(uid)
        verify_case(rows[uid],saved,omitted,new)
    assert visited == rows.keys()
    summary, blocks = summarize(rows)
    for path, data in (("results.json",summary),("task-metrics.json.gz",blocks)):
        save("blocks/ablation/"+path,data,verify)
    for run, r in summary.items():
        print(run,r["n"],r["pairs"]["Threat-OfflineOrder"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    run(cli.parse_args().verify)
