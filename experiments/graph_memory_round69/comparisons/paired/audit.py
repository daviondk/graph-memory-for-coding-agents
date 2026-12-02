"""Audit old choices; --repack also rebuilds logical requests from pinned local source."""
import argparse
import ast
import csv
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[2]
R60 = EXP / "graph_memory_round60/benchmark"
R61 = EXP / "graph_memory_round61/reading"
OLD = EXP / "sota_round/swe_context"
PANEL = (("hybrid_fusion", "full", "recall_five"), ("r61", "adaptive", "fixed_cv"))
OLD_ROOT = Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context")
FIELDS = (("symptom", 175), ("closure", 90), ("edits", 40))
METHODS = {"full": "full", "compact": "no_edits", "skip": "skip"}
PACK_RULE = "Address the current software issue. Treat the quoted prior session as historical evidence. Return the proposed change."
PINS = {}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def doc(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def read(path, pin=None):
    raw = path.read_bytes()
    if pin:
        assert sha(raw) == pin, path
    PINS[path.name if path.parent == OLD_ROOT else path.as_posix().split("experiments/")[-1].split("x20-bench-workspace/work/")[-1]] = sha(raw)
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def rows(path, pin):
    raw = path.read_bytes()
    assert sha(raw) == pin, path
    return [json.loads(row) for row in raw.splitlines()]


def load():
    pins = read(R61 / "schedule-seal.json")
    inputs = read(R60 / "inputs.json.gz", pins["r60/inputs.json.gz"])[:99]
    gold = read(R60 / "labels.json.gz", pins["r60/labels.json.gz"])[:99]
    plan = read(R61 / "schedules.json.gz", pins["schedules.json.gz"])["source/30"]["plans"]
    with (OLD / "matched_reader/paired.csv").open(newline="", encoding="utf-8") as f:
        paired = list(csv.DictReader(f))
    PINS["sota_round/swe_context/matched_reader/paired.csv"] = sha((OLD / "matched_reader/paired.csv").read_bytes())
    checks = read(R61 / "item-outcomes.json.gz")
    assert len(inputs) == len(gold) == len(plan) == len(paired) == len(checks) == 99
    panel = []
    for i, (x, y, z, c, check) in enumerate(zip(inputs, gold, plan, paired, checks)):
        assert x["task"] == y["task"] and i == int(c["ordinal"]) == check["ordinal"]
        assert x["repo"] == c["repo"] == check["repo"]
        pos = set(y["positive_ids"])
        methods = {"full": "full", "recall_five": "recall_five", **{k: METHODS[z[k]] for k in ("adaptive","fixed_cv")}}
        choices = {k: (x["ranks"]["fusion"][0] if v == "skip" else x["readers"][v][0]) for k,v in methods.items()}
        correct = {k: bool(v and v in pos) for k,v in choices.items()}
        assert correct["full"] == int(c["primary_1"]) and correct["recall_five"] == int(c["recall_five_1"])
        assert (choices["full"] != choices["recall_five"]) == int(c["recall_five_changed"])
        for k in ("adaptive","fixed_cv"):
            assert correct[k] == check["outcomes"][z[k]]["hit"]
        panel.append(dict(i=i, task=x["task"], repo=x["repo"], methods=methods, choices=choices, correct=correct))
    return panel


def pack_rows(src, panel):
    official = read(R60 / "source.json")["source_digests"]
    pins = read(src / "blind_commit.json", official["archive/blind_commit.json"])
    cards = {r["key"]: r for r in read(src / "cards.json", pins["cards.json"])}
    queries = read(src / "queries.json", pins["queries.json"])[:99]
    raws = rows(src / "qwen_calls.jsonl", official["archive/qwen_calls.jsonl"])
    follows = rows(src / "matched_reader/calls.jsonl", official["archive/matched_reader/calls.jsonl"])
    logs = {(r["ordinal"], r.get("arm","full")):r for r in raws+follows}
    assert len(logs) == 297 and len(cards) == 300
    text = (src / "choose.py").read_bytes()
    assert sha(text) == pins["choose.py"]
    constants = {n.targets[0].id: n.value.value for n in ast.parse(text).body if isinstance(n, ast.Assign)
                 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ("SYSTEM","MODEL")}
    def card(key):
        return {f:" ".join(cards[key][f].split()[:lim]) for f,lim in FIELDS}
    def canonical(obj):
        return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    records = []
    for row,q in zip(panel,queries,strict=True):
        i = row["i"]
        assert q["ordinal"] == i and q["group"] == "lite"
        upstream, downstream, byte_equal = {}, {}, {}
        for arm,method in row["methods"].items():
            selected = row["choices"][arm]
            if method == "skip":
                upstream[arm] = None
            else:
                log = logs[i,method]
                assert selected == log["choice"]
                options = []
                for j,key in enumerate(log["order"],1):
                    fields = card(key)
                    if method == "no_edits":
                        fields["edits"] = ""
                    options.append({"index":j,**fields})
                user = json.dumps({"current_issue":q["query"],"prior_experiences":options},ensure_ascii=False)
                messages = [{"role":"system","content":constants["SYSTEM"]},{"role":"user","content":user}]
                body = dict(model=constants["MODEL"],messages=messages,temperature=0,seed=20261116,max_tokens=12,stream=False)
                upstream[arm] = sha(json.dumps(body,ensure_ascii=False).encode())
                assert upstream[arm] == log["payload_sha256"]
            downstream[arm] = canonical({"model":constants["MODEL"],"messages":[{"role":"system","content":PACK_RULE},
                {"role":"user","content":canonical({"current_issue":q["query"],"prior_session":card(selected) if selected else None}).decode()}],
                "temperature":0,"seed":20261116,"max_tokens":2048,"stream":False})
        for title,a,b in PANEL:
            byte_equal[title] = downstream[a] == downstream[b]
        records.append(dict(i=i, reader=upstream, proposed_solver={k:sha(v) for k,v in downstream.items()}, byte_equal=byte_equal))
    return {"sources": {name:pins[name] for name in ("cards.json","queries.json","choose.py")} |
            {n:official["archive/"+n] for n in ("qwen_calls.jsonl","matched_reader/calls.jsonl","blind_commit.json")}, "rows":records}


def calculate(panel, packs):
    assert len(panel) == len(packs["rows"]) == 99
    result = {}
    for title,a,b in PANEL:
        c = Counter(dict.fromkeys(("both_correct","a_only","b_only","both_wrong","same_id","same_empty","different_id",
             "different_both_wrong","different_both_correct","reader_equal_both_called","reader_different_both_called",
             "reader_both_skipped","reader_one_skipped","new_solver_equal_bytes","original_solver_hash_pairs"),0))
        changed = []
        for row,receipt in zip(panel,packs["rows"],strict=True):
            i = row["i"]
            assert i == receipt["i"]
            xa,xb = (row["choices"][k] for k in (a,b))
            ya,yb = (row["correct"][k] for k in (a,b))
            c[{(True,True):"both_correct",(True,False):"a_only",(False,True):"b_only",(False,False):"both_wrong"}[ya,yb]] += 1
            if xa == xb:
                c["same_id" if xa else "same_empty"] += 1
            else:
                c["different_id"] += 1
                c["different_both_correct"] += int(ya and yb)
                c["different_both_wrong"] += int(not ya and not yb)
            ra,rb = (receipt["reader"][k] for k in (a,b))
            key = ("reader_both_skipped" if ra is None and rb is None else "reader_one_skipped") if ra is None or rb is None else (
                   "reader_equal_both_called" if ra == rb else "reader_different_both_called")
            c[key] += 1
            same = receipt["proposed_solver"][a] == receipt["proposed_solver"][b]
            assert same == receipt["byte_equal"][title]
            c["new_solver_equal_bytes"] += same
            if not same: changed.append(row["task"])
        different = 99 - c["new_solver_equal_bytes"]
        result[title] = dict(a=a,b=b,counts=dict(c), conditional_different_task_ids=changed,
            proposed_unique_solver_runs_for_absolute_scores=99+different, proposed_solver_runs_for_difference_only=2*different)
    return result


if __name__ == "__main__":
    entry = argparse.ArgumentParser(description=__doc__)
    entry.add_argument("--repack", type=Path, help="directory with SHA-pinned reader logs, queries and cards")
    entry.add_argument("--write", action="store_true", help="write receipts instead of checking frozen files")
    args = entry.parse_args()
    base = load()
    pins_after_load = dict(PINS)
    path = HERE / "packet_hashes.json.gz"
    if args.repack:
        packed = pack_rows(args.repack, base)
        if args.write:
            path.write_bytes(gzip.compress(doc(packed),mtime=0))
        else:
            assert packed == read(path)
    else:
        packed = read(path)
    result = dict(panel=calculate(base,packed), input_sha256=pins_after_load | {"packet_hashes.json.gz":sha(path.read_bytes())},
                  origins=packed["sources"], items=base)
    dest = HERE / "results.json.gz"
    if args.write:
        dest.write_bytes(gzip.compress(doc(result),mtime=0))
    else:
        assert result == read(dest)
    print(json.dumps({k:v["counts"] for k,v in result["panel"].items()},sort_keys=True))
