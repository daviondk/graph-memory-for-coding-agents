"""Grade sealed predictions and preserve dependence of repeats within tasks."""
import argparse
from collections import Counter

import numpy as np

from predict import ARMS, EXP, HERE, KINDS, PANELS, STRONG, archived, data, digest, load, previous, save


def metrics(tp, pred, gold):
    return {"TP": tp, "FP": pred - tp, "FN": gold - tp,
            "P": tp / pred if pred else 0, "R": tp / gold if gold else 0,
            "F1": 2 * tp / (pred + gold) if pred + gold else 0}


def draws_for(tasks, calendar):
    projects = sorted({calendar[t]["repo"] for t in tasks})
    rng = np.random.default_rng(80029)
    strata = [[i for i, t in enumerate(tasks) if calendar[t]["repo"] == p] for p in projects]
    return np.concatenate([rng.choice(s, size=(10000, len(s))) for s in strata], axis=1)


def evaluate(cases, truth, tasks, calendar, micro):
    by_arm = {}
    arrays = {}
    grid = []
    draws = draws_for(tasks, calendar)
    for arm in ARMS:
        runs = []
        counts = []
        added, correct = 0, 0
        for rep in (1, 2, 3):
            answers = {}
            cell = []
            for task in tasks:
                row = cases[task, rep]
                add = row["extra"][arm]
                answer = set(row["original"])
                if add is not None:
                    assert add not in answer
                    answer.add(add)
                    added += 1
                    correct += int(add in truth[task])
                answers[task] = answer
                hit = len(truth[task] & answer)
                cell.append([hit, len(answer), len(truth[task])])
                grid.append([task, rep, arm, hit, len(answer), len(truth[task]), add, None if add is None else add in truth[task]])
            array = np.array(cell, dtype=np.int64)
            counts.append(array)
            m = metrics(*map(int, array.sum(axis=0)))
            if micro is not None:
                native = micro(answers, {t: truth[t] for t in tasks})
                assert native["n"] == len(tasks)
                assert all(abs(native[k] - v) < 1e-12 for k, v in m.items())
            runs.append(m)
        cube = np.array(counts)
        arrays[arm] = cube
        by_arm[arm] = dict(by_run=runs, mean={k: float(np.mean([r[k] for r in runs])) for k in ("P", "R", "F1")},
                           sums={k: sum(r[k] for r in runs) for k in ("TP", "FP", "FN")},
                           added=added, correct=correct, added_precision=correct / added if added else None)
    contrasts = {}
    sampled = {}
    for arm, cube in arrays.items():
        reselected = cube[:, draws, :].sum(axis=2)
        sampled[arm] = (2 * reselected[:, :, 0] / (reselected[:, :, 1] + reselected[:, :, 2])).mean(axis=0)
    pairs = [(a, "base") for a in ARMS[1:]]
    pairs += [("confirmed", "current_matched"), ("current_prefer_history", "current")]
    for first, second in pairs:
        shift = sampled[first] - sampled[second]
        a, b = arrays[first], arrays[second]
        if (first, second) in pairs[-2:]:
            assert np.array_equal(a[:, :, 1], b[:, :, 1])
        diff = 2 * a[:, :, 0] / a[:, :, 1:].sum(axis=2) - 2 * b[:, :, 0] / b[:, :, 1:].sum(axis=2)
        totals = diff.mean(axis=0)
        contrasts[f"{first}_vs_{second}"] = dict(
            F1=by_arm[first]["mean"]["F1"] - by_arm[second]["mean"]["F1"],
            ci=list(np.quantile(shift, [.025, .975])),
            row_plus=int((diff > 0).sum()), row_minus=int((diff < 0).sum()), row_equal=int((diff == 0).sum()),
            task_plus=int((totals > 0).sum()), task_minus=int((totals < 0).sum()), task_equal=int((totals == 0).sum()))
    return {"tasks": len(tasks), "arms": by_arm, "contrasts": contrasts}, grid


def costs(calendar, raw, historic):
    receipts = load(HERE / "base-read.json.gz")
    all_files = [f for task in receipts.values() for f in task["anchors"].values()]
    summary = dict(trees=len(receipts), tree_entries=sum(r["tree_entries"] for r in receipts.values()),
                   tree_decoded_bytes=sum(r["tree_bytes"] for r in receipts.values()),
                   distinct_base_files=len(all_files), file_decoded_bytes=sum(r["bytes"] for r in all_files),
                   distinct_blobs=len({f["blob"] for f in all_files}),
                   parsing=dict(Counter(f["status"] for f in all_files)),
                   import_edges=sum(len(f["imports"]) for f in all_files), by_kind={})
    _, donors = previous.histories()
    writes = {(v["id"], v["run"], v["kind"]): v["outcome"] for v in load(STRONG / "writes.json.gz")
              if v["method"] == "codex"}
    for kind in KINDS:
        count = Counter()
        for (task, run, k), row in historic.items():
            if k != kind:
                continue
            anchors = set(row["original"]) & receipts[task]["anchors"].keys()
            donor_entries = [writes[d, run, k] for d in donors[task]]
            count.update({"queries": 1, "original_path_occurrences": len(row["original"]),
                          "coordinator_full_path_occurrences": len(raw[task, run, "ds_nospawn"]["files"]),
                          "coordinator_base_mismatches": int(raw[task, run, "ds_nospawn"]["run_commit"] != calendar[task]["base"]),
                          "history_rows_with_candidate": int(bool(row["policies"]["outcome"]["edge"]["swap"])),
                          "R79_donor_record_visits": len(donor_entries),
                          "R79_donor_path_visits": sum(map(len, donor_entries)),
                          "R79_candidate_probe_visits": len(row["policies"]["outcome"]["edge"]["probes"]),
                          "python_file_visits_no_cache": len(anchors),
                          "python_bytes_no_cache": sum(receipts[task]["anchors"][p]["bytes"] for p in anchors)})
        summary["by_kind"][kind] = dict(count)
    return summary


def grade(verify, upstream):
    seal = load(HERE / "seal.json")
    assert all(digest(EXP / rel) == sig for rel, sig in seal.items())
    calendar, raw, historic, _ = data()
    rows = load(HERE / "predictions.json.gz")
    labels = load(STRONG / "gold.json.gz")
    assert set(labels) == set(calendar)
    native = archived.author_functions()["micro"] if upstream else None
    results = {"cost": costs(calendar, raw, historic), "systems": {}}
    old_results = load(STRONG / "results.json.gz")
    scores = []
    checked = 0
    for panel in PANELS:
        for kind in KINDS:
            truth = {t: set(v[kind]) for t, v in labels.items() if v[kind]}
            cases = {(r["id"], r["run"]): r for r in rows if r["panel"] == panel and r["kind"] == kind}
            groups = {"all": sorted(truth)}
            for project in sorted({v["repo"] for v in calendar.values()}):
                groups[project.split("/")[-1]] = [t for t in sorted(truth) if calendar[t]["repo"] == project]
            strata = {}
            for project, tasks in groups.items():
                stats, grid = evaluate(cases, truth, tasks, calendar, native)
                strata[project] = stats
                checked += 3 * len(ARMS)
                if project == "all":
                    ref = old_results["systems"][kind]["codex"]["arms"]["original"]
                    assert all(abs(v - ref["mean"][k]) < 1e-12 for k, v in stats["arms"]["base"]["mean"].items())
                    scores.extend([[panel, kind, *s] for s in grid])
            results["systems"].setdefault(panel, {})[kind] = strata
    results["score_cells"] = checked
    save(HERE / "results.json.gz", results, verify)
    save(HERE / "scores.json.gz", scores, verify)
    print("run x arm x panel x outcome x sample", checked, "upstream scorer", bool(native), "row scores", len(scores))
    for panel in PANELS:
        for kind in KINDS:
            m = results["systems"][panel][kind]["all"]
            print(panel, kind, [(a, m["arms"][a]["correct"], m["arms"][a]["added"], round(m["arms"][a]["mean"]["F1"], 4)) for a in ARMS])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    cli.add_argument("--upstream", action="store_true", help="Compare every cell to the pinned author scorer")
    args = cli.parse_args()
    grade(args.verify, args.upstream)
