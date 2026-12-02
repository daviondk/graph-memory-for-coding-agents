"""Evaluate already-frozen Agentless hand-offs with the published IssueLoc scorer."""
import argparse
from collections import Counter
import gzip
import json
import re
import statistics
import tempfile

from run_transfer import ROOT, METHODS, digest, get_rows, key_parts, pack, save

LABELS_SHA = "4740d4d39362539ef80334406c841743e38cc0cce12776babf8af16cb1281c7c"


def project_labels():
    from predict import fetch, ISS
    valid = {row["id"] for row in get_rows(ROOT / "predictions.jsonl.gz")}
    raw = fetch(ISS + "issueloc_bench_manifest/labels/transformed_swe_bench.jsonl")
    assert digest(raw) == LABELS_SHA
    gold = []
    for row in map(json.loads, raw.splitlines()):
        stem, pr, _ = re.fullmatch(r"(.+)__pr(\d+)__([0-9a-f]+)", row["instance_id"]).groups()
        key = stem + "-" + pr
        if key in valid:
            gold.append({"id": key, "gold": row["gold_files"]})
    assert len({r["id"] for r in gold}) == len(gold)
    gold.sort(key=lambda r: key_parts(r["id"]))
    manifest = {"upstream_sha256": LABELS_SHA, "eligible_rows": len(gold),
                "projection_jsonl_sha256": save("file_labels.jsonl.gz", pack(gold))}
    (ROOT / "label_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def score():
    from score import issue_functions, paired_interval
    labels = {row["id"]: row["gold"] for row in get_rows(ROOT / "file_labels.jsonl.gz")}
    inputs = {row["id"]: row for row in get_rows(ROOT / "inputs.jsonl.gz")}
    predictions = get_rows(ROOT / "predictions.jsonl.gz")
    for filename, manifest_name, field in (
        ("inputs", "prediction_manifest", "inputs_jsonl_sha256"),
        ("predictions", "prediction_manifest", "predictions_jsonl_sha256"),
        ("file_labels", "label_manifest", "projection_jsonl_sha256"),
    ):
        expected = json.loads((ROOT / (manifest_name + ".json")).read_text())[field]
        assert digest(gzip.decompress((ROOT / (filename + ".jsonl.gz")).read_bytes())) == expected
    summary = {"eligible": len(labels), "unlabeled": sorted(set(inputs)-set(labels)), "panels": {}}
    outcomes = []
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        evaluate, metrics = issue_functions(temp)
        for panel in ("disjoint", "overlap"):
            targets = {(k, None): {"gold_files": v} for k,v in labels.items() if inputs[k]["panel"] == panel}
            ranked = {r["id"]: {m: [inputs[r["id"]]["files"][i] for i in order[:3]]
                                for m,order in r["orders"].items()}
                      for r in predictions if (r["id"], None) in targets}
            rows = []
            for key, methods in ranked.items():
                row = {"id": key, "panel": panel, "recall3": {}, "f1": {}, "hit3": {}, "exact": {}}
                for method, files in methods.items():
                    p, g = metrics.prepare_files_for_scoring(files, labels[key], ignore_md_changes=True)
                    counts = metrics.file_scores(p, g)
                    row["recall3"][method] = metrics.gold_file_recall_at_k(p, g, 3)
                    row["f1"][method] = counts["f1"]
                    row["hit3"][method] = metrics.hit_at_k(p, g, 3)
                    row["exact"][method] = counts["exact"]
                rows.append(row)
            values = {}
            for m in METHODS:
                proposals = [{"instance_id": k, "predicted_files": v[m]} for k,v in ranked.items()]
                result = evaluate(targets, proposals, ignore_md_changes=True)
                values[m] = {k: result[k] for k in ("instances_scored", "recall_at_3", "hit_at_3",
                                                       "f1", "micro_f1", "exact_match")}
                for field, official in (("recall3","recall_at_3"),("f1","f1"),("hit3","hit_at_3"),("exact","exact_match")):
                    assert abs(statistics.mean(row[field][m] for row in rows) - result[official]) < 1e-12
            paired = {m: paired_interval(rows, "recall3", m) for m in ("DIR","MEM")}
            lengths = {}
            for name, low, high in (("0_to_3",0,3),("4_to_5",4,5)):
                group = [r for r in rows if low <= len(inputs[r["id"]]["files"]) <= high]
                lengths[name] = {"n": len(group),
                                  "recall3": {m: statistics.mean(r["recall3"][m] for r in group)
                                              for m in METHODS} if group else {}}
            target_counts = Counter(len(set(metrics.prepare_files_for_scoring([], labels[k], ignore_md_changes=True)[1]))
                                    for k in ranked)
            summary["panels"][panel] = {
                "eligible": len(rows), "repositories": len({key_parts(k)[0] for k in ranked}),
                "empty": sum(not inputs[k]["files"] for k in ranked),
                "target_sizes": dict(sorted(target_counts.items())), "metrics": values, "paired": paired,
                "lengths": lengths,
                "changed_top3_sets": {m: sum(set(v["BASE"]) != set(v[m]) for v in ranked.values())
                                      for m in METHODS}}
            outcomes.extend(rows)
    summary["paired_jsonl_sha256"] = save("paired.jsonl.gz", pack(outcomes))
    (ROOT / "results.json").write_text(json.dumps(summary, indent=2) + "\n")
    print({k: {m: v["metrics"][m]["recall_at_3"] for m in ("BASE", "DIR", "MEM")}
           for k, v in summary["panels"].items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", action="store_true", help="download and project the public gold, then exit")
    if parser.parse_args().project:
        project_labels()
    else:
        score()
