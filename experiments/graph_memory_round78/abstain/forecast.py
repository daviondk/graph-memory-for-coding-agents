"""Build the hand-off graph before the current write. No transfer labels are loaded."""
import argparse
from collections import defaultdict
from hashlib import sha256
import gzip
from itertools import combinations
import json
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
DEV = EXP / "graph_memory_round76/official"
EXT = EXP / "graph_memory_round77/deploc"
MODELS = ("LENGTH", "LOCAL", "POP", "GRAPH")


def read_rows(path):
    return [json.loads(line) for line in gzip.decompress(path.read_bytes()).splitlines()]


def read_json(path):
    return json.loads(path.read_bytes())


def canonical(rows):
    return b"".join((json.dumps(x, separators=(",", ":"), ensure_ascii=True) + "\n").encode() for x in rows)


def verified_rows(directory, data, manifest, field):
    rows = read_rows(directory / data)
    expected = read_json(directory / manifest)[field]
    assert sha256(canonical(rows)).hexdigest() == expected
    return rows


def ranking_records():
    raw = verified_rows(DEV, "inputs.jsonl.gz", "prediction_manifest.json", "projection_jsonl_sha256")
    src = [{"id":x["id"], "repo":x["id"].rsplit("-", 1)[0], "seq":int(x["id"].rsplit("-", 1)[1]),
            "run":1, "files":x["files"]} for x in raw]
    raw = verified_rows(EXT, "inputs.jsonl.gz", "prediction_manifest.json", "inputs_sha256")
    dst = [{"id":x["id"], "repo":x["repo"], "seq":x["id"], "run":x["run"], "files":x["ranking"]} for x in raw]
    assert len({r["id"] for r in src}) == 300 and len({(r["id"], r["run"]) for r in dst}) == 87
    assert not {r["repo"].replace("__","/") for r in src} & {r["repo"] for r in dst}
    assert all(len(set(r["files"])) == len(r["files"]) for r in src + dst)
    return src, dst


def edge(x, y):
    return (x,y) if x < y else (y,x)


def features(records, reverse=False):
    partitions = defaultdict(list)
    for row in records:
        partitions[row["repo"], row["run"]].append(row)
    result = []
    sizes = {}
    for (repo, run), part in sorted(partitions.items()):
        vertices, edges = set(), set()
        tests = writes = 0
        for row in sorted(part, key=lambda x:x["seq"], reverse=reverse):
            files = row["files"]
            x = {"id":row["id"], "repo":repo, "run":run, "n":len(files)}
            if len(files) >= 4:
                f = files[3]
                x["length"] = min(6,len(files))
                x["local"] = any(PurePosixPath(f).parent == PurePosixPath(p).parent for p in files[:3])
                x["pop"] = f in vertices
                x["degree"] = sum(edge(f,p) in edges for p in files[:3])
                assert 0 <= x["degree"] <= 3 and (not x["degree"] or x["pop"])
                tests += 3
            result.append(x)
            first = sorted(files[:4])
            writes += len(first)*(len(first)-1)//2
            vertices.update(first)
            edges.update(combinations(first,2))
        sizes[f"{repo}@{run}"] = {"tasks":len(part),"stored_paths":len(vertices),
                                  "stored_edges":len(edges),"edge_lookups":tests,"edge_writes":writes}
    return result, sizes


def labels_dev():
    rows = verified_rows(DEV, "file_labels.jsonl.gz", "label_manifest.json", "projection_jsonl_sha256")
    return {r["id"]:set(r["loc"]) for r in rows if r.get("loc")}


def buckets(x, method):
    a = (x["length"],)
    yield a
    if method != "LENGTH":
        b = a + (x["local"],)
        yield b
        if method == "GRAPH":
            yield b + ("degree", x["degree"])
        elif method == "POP":
            yield b + ("seen", x["pop"])


class Fit:
    def __init__(self, rows, gold, files, exclude):
        stats = defaultdict(lambda:[0,0])
        base_correct = base_count = gold_count = 0
        self.training_repos = set()
        self.training_ids = set()
        for x in rows:
            key = x["id"]
            if x["repo"] == exclude or key not in gold:
                continue
            self.training_repos.add(x["repo"])
            self.training_ids.add(key)
            paths = files[key]
            y = gold[key]
            base_correct += len(set(paths[:3]) & y)
            base_count += min(3,len(paths))
            gold_count += len(y)
            if x["n"] < 4:
                continue
            for b in {(), *buckets(x,"GRAPH"), *buckets(x,"POP")}:
                stats[b][0] += int(paths[3] in y)
                stats[b][1] += 1
        self.stats = stats
        self.cut = base_correct/(base_count + gold_count)
        assert exclude not in self.training_repos

    def scores(self, x):
        if x["n"] < 4:
            return {}
        hits, count = self.stats[()]
        scores = {}
        for m in MODELS:
            p = (hits+1)/(count+2)
            for key in buckets(x,m):
                yes, n = self.stats.get(key,(0,0))
                p = (yes+8*p)/(n+8)
            scores[m] = p
        return scores


def main(verify):
    source, dst = ranking_records()
    dev, size_dev = features(source)
    files = {r["id"]:r["files"] for r in source}
    gold = labels_dev()
    repos = sorted({r["repo"] for r in dev})
    fitted = {repo:Fit(dev,gold,files,repo) for repo in [*repos,None]}
    out = []
    sizes = {"DEV":size_dev}
    for split, rows in (("DEV", dev), ("TRANSFER", dst), ("TRANSFER_REVERSE", dst)):
        if split != "DEV":
            rows, sizes[split] = features(rows, reverse=split.endswith("REVERSE"))
        for x in rows:
            model = fitted[x["repo"] if split == "DEV" else None]
            assert x["id"] not in model.training_ids
            scores = model.scores(x)
            out.append({"split":split, **x, "cut":model.cut, "scores":scores,
                        "choose":[m for m,v in scores.items() if v>model.cut]})
    out.sort(key=lambda r:(r["split"],r["repo"],r["id"],r["run"]))
    raw = canonical(out)
    info = {"prediction_jsonl_sha256":sha256(raw).hexdigest(),"rows":len(out),"sizes":sizes,
            "fits":{str(k):{"projects":sorted(m.training_repos), "tasks":len(m.training_ids),
                            "fit_eligible_fourths":m.stats[()][1],"cut":m.cut} for k,m in fitted.items()}}
    if verify:
        assert canonical(read_rows(HERE/"predictions.jsonl.gz")) == raw
        assert info == read_json(HERE/"prediction_manifest.json")
        print("Verified",len(out),"graph-state observations, predictions and all training partitions.")
    else:
        (HERE/"predictions.jsonl.gz").write_bytes(gzip.compress(raw,mtime=0))
        (HERE/"prediction_manifest.json").write_text(json.dumps(info,indent=2)+"\n", encoding="utf-8")
        print("Frozen",len(out),"decisions; sha256",info["prediction_jsonl_sha256"])


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    main(p.parse_args().verify)
