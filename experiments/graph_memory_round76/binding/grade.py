"""Grade frozen file choices against the VibeMemBench old-side localization projection."""
import gzip
import json
import sys
from collections import Counter
import numpy as np
from cards import HERE, MODES, archive


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def compare(rows, choices, control, weights, group_indices):
    hits = np.asarray([[row["hit"][k] for k in (choices, control)] for row in rows], dtype=int)
    delta = hits[:, 0] - hits[:, 1]
    grouped = np.bincount(group_indices, weights=delta, minlength=weights.shape[1])
    sizes = np.bincount(group_indices)
    bootstrap = (weights @ grouped) / (weights @ sizes)
    return dict(delta=float(delta.mean()), ci95=np.quantile(bootstrap,[.025,.975]).tolist(),
                wins=int(sum(delta>0)), losses=int(sum(delta<0)), both_hit=int(hits.min(axis=1).sum()),
                both_miss=int((1-hits.max(axis=1)).sum()),
                changed=sum(r["selected"][choices]!=r["selected"][control] for r in rows))


def grade():
    inputs = read(HERE/"inputs.json.gz")
    decisions = read(HERE/"decisions.json.gz")
    calls = read(HERE/"calls.json.gz")
    labels = {r["id"]:set(r["gold"]) for r in read(HERE.parents[1]/"graph_memory_round74/official/observed.json.gz")}
    assert {r["id"] for r in inputs} == set(decisions) == set(labels)
    rows = []
    for r in inputs:
        iid, base = r["id"], r["base"]
        selected = {"base":base[0] if base else None}
        for layout in ("A","B"):
            for name in MODES:
                selected[layout+"_"+name] = decisions[iid][layout][name]["file"]
        assert all(p is None or p in base for p in selected.values())
        rows.append(dict(id=iid,repo=r["repo"],n=len(base),notes=sum(c is not None for c in r["cards"].values()),
                         selected=selected,hit={k:int(p in labels[iid]) for k,p in selected.items()},
                         oracle=int(bool(set(base)&labels[iid]))))
    repos = sorted({r["repo"] for r in rows})
    groups = [repos.index(r["repo"]) for r in rows]
    rng = np.random.default_rng(76013)
    draws = rng.integers(len(repos),size=(20000,len(repos)))
    weights = np.array([np.bincount(line,minlength=len(repos)) for line in draws])
    pairs = [(side+"_linked",side+"_"+mode) for side in "AB" for mode in ("unbound","names","rotated")]
    pairs += [(side+"_"+mode,"base") for side in "AB" for mode in MODES]
    pairs += [("B_"+mode,"A_"+mode) for mode in MODES]
    diffs = {a+"-vs-"+b:compare(rows,a,b,weights,groups) for a,b in pairs}
    hit = {k:sum(r["hit"][k] for r in rows) for k in rows[0]["hit"]}
    counters = Counter()
    for r in inputs:
        for selections in decisions[r["id"]].values():
            used = [calls[s["call"]] for s in selections.values() if s["call"] is not None]
            assert len({c["n_input"] for c in used})<=1
            counters["logical_inferences"]+=len(used)
            counters["logical_input_tokens"]+=sum(c["n_input"] for c in used)
            counters["logical_padding_tokens"]+=sum(calls[s["call"]]["n_input"]-s["unpadded"] for s in selections.values() if s["call"])
            counters["invalid_or_unanswered_choices"]+=sum(s["call"] is not None and s["file"] is None for s in selections.values())
    summary = dict(n=len(rows),repos=len(repos),menus=dict(sorted(Counter(r["n"] for r in rows).items())),
                   linked_notes=sum(r["notes"] for r in rows),hit1=hit,menu_oracle=sum(r["oracle"] for r in rows),
                   comparisons=diffs,physical_calls=len(calls),physical_input_tokens=sum(c["n_input"] for c in calls.values()),
                   physical_output_tokens=sum(c["n_output"] for c in calls.values()),
                   timed_seconds=round(sum(c["elapsed_s"] or 0 for c in calls.values()),3),
                   transport_errors=sum(len(c["transport_errors"]) for c in calls.values()),**counters)
    return rows, summary


if __name__=="__main__":
    rows,summary=grade()
    verify="--verify" in sys.argv
    archive(HERE/"per-task.json.gz",rows,verify)
    raw=(json.dumps(summary,indent=2,sort_keys=True)+"\n").encode()
    if verify: assert (HERE/"results.json").read_bytes()==raw
    else: (HERE/"results.json").write_bytes(raw)
    print(summary["hit1"], summary["comparisons"]["A_linked-vs-A_unbound"])
