"""Replay a fixed source-aware shortlist rule on three published Oko runs."""
import argparse
from collections import defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
import random
from statistics import mean
import sys
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
PARENT = EXP / "graph_memory_round65/codenib"
sys.path.insert(0, str(PARENT))
from predict import promote
from links import targets

CACHE = Path("D:/CodexResearch/x20-r55-edit-history")
SOURCE = ("https://raw.githubusercontent.com/bartlomein/oko/9a8094edef23f0c3cb6d31ea511aa6597f430dfd/"
          "benchmarks/published/0.9.1/agent-retrieval-bench/details/")
HASHES = [
    "c5a7f218fe1c1aead870acef2d8939da1884e0e4d30cec78f23cef41f05420cf",
    "5f3820832a2801e54a96668d4a349b74fb06a259489c1a0ca6edcc113ce05567",
    "16a82c99312a34d354fd81a3b68164808e1dd9273579b2554c7c9327311e20e3",
]
METRICS = ("Recall@5", "Recall@20", "Hit@5", "MRR")
METHODS = ("native", "content", "placebo")


def read(path):
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    return json.loads(data)


def save(name, value, verify):
    path = HERE / name
    if verify:
        assert read(path) == value, name
        return
    if path.suffix == ".gz":
        data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        path.write_bytes(gzip.compress(data, mtime=0))
    else:
        path.write_bytes((json.dumps(value, indent=2, sort_keys=True) + "\n").encode())


def originals(index):
    name = f"oko-0.9.1-run{index + 1}_details.jsonl"
    local = CACHE / name
    if local.exists():
        data = local.read_bytes()
    else:
        with urlopen(SOURCE + name, timeout=60) as response:
            data = response.read()
    assert sha256(data).hexdigest() == HASHES[index]
    for line in data.splitlines():
        yield json.loads(line)


def forecast(verify):
    source = read(PARENT / "sources.json.gz")
    refs = read(PARENT / "source-refs.json.gz")
    context = read(EXP / "graph_memory_round64/dispatch/base4-inputs.json.gz")
    predictions = []
    for index in range(3):
        panel = {}
        for record in originals(index):
            q = record["sample_id"]
            row = context[q]
            assert (record["repo"], record["base_commit"]) == (row["repo"], row["base"])
            paths = record["ranked_files"][:20]
            assert len(paths) == len(set(paths))
            anchors = row["anchors"]
            source_id = source["queries"][q]
            confirmed = set()
            if source_id in refs:
                confirmed = targets(refs[source_id], anchors[0], row["repo"], paths)
            evidence = {i for i, p in enumerate(paths) if p in confirmed}
            locked = {i for i, p in enumerate(paths) if p in anchors}
            native = list(range(len(paths)))
            content, chosen = promote(native, locked, evidence, paths)
            placebo, substitutes = promote(native, locked, evidence, paths, placebo=True)
            assert q not in panel
            panel[q] = dict(native=native, content=content, placebo=placebo, matched=sorted(evidence),
                            locked=sorted(locked), chosen=chosen, substitutes=substitutes,
                            shortlist_hash=sha256(json.dumps(paths,ensure_ascii=True).encode()).hexdigest())
        assert len(panel) == 345 and set(panel) == set(context)
        predictions.append(panel)
    save("ranks.json.gz", predictions, verify)


def measure(paths, gold):
    locations = [i for i, path in enumerate(paths, 1) if path in gold]
    return {"Recall@5": sum(i <= 5 for i in locations) / len(gold),
            "Recall@20": sum(i <= 20 for i in locations) / len(gold),
            "Hit@5": int(any(i <= 5 for i in locations)), "MRR": 1 / min(locations) if locations else 0}


def paired(rows, left, right, metric):
    by_repo = defaultdict(list)
    for row in rows.values():
        by_repo[row["repo"]].append(row["scores"][left][metric] - row["scores"][right][metric])
    names = sorted(by_repo)
    assert len(names) == 25
    effects = [d for group in by_repo.values() for d in group]
    counts = [len(by_repo[n]) for n in names]
    sums = [sum(by_repo[n]) for n in names]
    rng = random.Random(660755)
    bootstrap = []
    for _ in range(10000):
        sample = rng.choices(range(len(names)), k=len(names))
        bootstrap.append(sum(sums[i] for i in sample) / sum(counts[i] for i in sample))
    bootstrap.sort()
    tol = 1e-12
    return dict(delta=mean(effects), interval=[bootstrap[249], bootstrap[9749]],
                wins=sum(d>tol for d in effects), losses=sum(d< -tol for d in effects),
                ties=sum(abs(d)<=tol for d in effects), project_equal=mean(map(mean,by_repo.values())))


def grade(verify):
    predictions = read(HERE / "ranks.json.gz")
    reference = read(EXP / "graph_memory_round63/codenib/source_audit/canonical.json.gz")
    codenib = read(PARENT / "base4-graded.json.gz")
    cases = {}
    per_run = []
    for index, panel in enumerate(predictions):
        scores = []
        changed = cleared = checks = 0
        for record in originals(index):
            q = record["sample_id"]
            gold = set(record["gold_files"])
            assert gold == set(reference[q]["gold_files"]) and gold
            assert (record["repo"],record["base_commit"]) == (reference[q]["repo"],reference[q]["base"])
            paths = record["ranked_files"]
            assert len(set(paths)) == len(paths)
            frozen = panel[q]
            assert frozen["shortlist_hash"] == sha256(json.dumps(paths[:20],ensure_ascii=True).encode()).hexdigest()
            outcomes = {m:measure([paths[i] for i in frozen[m]] + paths[20:], gold) for m in METHODS}
            for metric in ("MRR","Recall@5","Recall@20"):
                assert abs(outcomes["native"][metric] - record["metrics"][metric]) < 1e-6
                checks += 1
            assert len({outcomes[m]["Recall@20"] for m in METHODS}) == 1
            changed += set(frozen["content"][:5]) != set(frozen["native"][:5])
            eligible = set(frozen["matched"]) - set(frozen["locked"])
            mobile = [i for i in frozen["native"] if i not in frozen["locked"]]
            if mobile:
                eligible.discard(mobile[0])
            cleared += any(paths[i] in gold and i >= 5 for i in eligible)
            scores.append(outcomes)
            cases.setdefault(q,dict(repo=record["repo"],runs=[]))["runs"].append(outcomes)
        per_run.append(dict(queries=len(scores),native_checks=checks,changed_top5=changed,
                            queries_with_promotable_gold_below5=cleared,
                            averages={m:{v:mean(row[m][v] for row in scores) for v in METRICS} for m in METHODS}))
    for q,r in cases.items():
        assert len(r["runs"]) == 3
        r["scores"] = {m:{k:mean(a[m][k] for a in r["runs"]) for k in METRICS} for m in METHODS}
        for label,method in [("CodeNib","native"),("R65","path_history_content")]:
            r["scores"][label] = {k:codenib[q]["scores"][method][k] for k in METRICS}
    averaged = {m:{k:mean(r["scores"][m][k] for r in cases.values()) for k in METRICS}
                for m in (*METHODS,"CodeNib","R65")}
    contrasts = {}
    for a,b in (("content","native"),("content","placebo"),("R65","native"),("CodeNib","native")):
        contrasts[f"{a}-{b}"] = {m:paired(cases,a,b,m) for m in METRICS}
    save("per-query.json.gz",cases,verify)
    save("results.json",dict(averages=averaged,contrasts=contrasts,per_run=per_run,
                             original_hashes=HASHES,source=SOURCE,queries=len(cases),repos=25),verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("predict","grade"))
    parser.add_argument("--verify", action="store_true")
    options = parser.parse_args()
    action = forecast if options.step == "predict" else grade
    action(options.verify)
