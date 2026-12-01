"""Synthetic extraction edge cases and an aggregate audit from the released anonymous ranks."""
import gzip
import json
from collections import Counter
from pathlib import Path

from extract import episodes, file_text, checkout
from replay import direct, online

HERE = Path(__file__).resolve().parent


def fixture():
    rows = [{"type":"user", "message":{"content":"instance_id: sample\nproblem_statement: sample"}}]
    def call(mid, tid, path):
        rows.append({"type":"assistant", "message":{"id":mid, "content":[{"type":"tool_use","id":tid,"name":"Read","input":{"file_path":path}}]}})
    def receipt(tid, fail=False):
        rows.append({"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":tid,"is_error":fail,"content":"1\tline"}]}})
    def single(mid, path, fail=False):
        call(mid, mid, path)
        receipt(mid, fail)
    single("1", "./a/testbed/p.py")
    single("2", "./a/testbed/c.py", True)
    single("3", "./a/testbed/p.py")
    single("4", "./a/outside.py")
    call("batch","b1","./a/testbed/x.py")
    call("batch","b2","./a/testbed/y.py")
    receipt("b2")
    receipt("b1")
    single("5", "./a/testbed/q.py")
    call("6", "6", "./a/testbed/x.py")
    call("7", "7", "./a/testbed/y.py")
    receipt("7")
    receipt("6")
    single("8", "./a/testbed/p.py")
    segs, counts = episodes(b"\n".join(json.dumps(r).encode() for r in rows), "sample")
    assert segs == [[0], [1], [0]] and counts["boundaries"] == 2
    assert counts["batch_groups"] == counts["overlap_clusters"] == counts["single_error"] == 1
    assert counts["retained_reads"] == 4 and counts["single_confirmed_in_overlap"] == 2
    assert checkout("./a/testbed/../hidden.py") is None
    assert file_text("1\tline") and not file_text("<tool_use_error>file not found")
    test = [0,1,0,1,2,0,3]
    assert list(online(test))[-1]["changed"]
    assert list(online(test))[-1] == direct(test[:-1], test[-1])


def main():
    fixture()
    inputs = json.loads((HERE/"inputs.json").read_bytes())
    seq = json.loads(gzip.decompress((HERE/"sequences.json.gz").read_bytes()))
    ranks = json.loads(gzip.decompress((HERE/"ranks.json.gz").read_bytes()))
    results = json.loads((HERE/"results.json").read_bytes())
    n = len(ranks)
    assert n == sum(max(0,len(ep)-1) for row in seq for ep in row.get("episodes", []))
    assert n == results["scopes"]["all"]["n"] == results["sequence_prefix_audits"]
    assert len({(r["session"], r["episode"], r["position"]) for r in ranks}) == n
    assert len(seq) == inputs["traces"]
    assert len({r["session"] for r in ranks}) == results["contributing_sessions"]
    totals = Counter()
    for row in seq:
        totals.update(row.get("counts",{}))
    assert all(inputs["counts"][key] == v for key,v in totals.items())
    for name in ("all", "repeat"):
        selected = [r for r in ranks if name == "all" or r["repeat"]]
        for i, method in enumerate(results["rules"]):
            refs = results["scopes"][name]["means"][method]
            inv = [1/r["ranks"][i] if r["ranks"][i] else 0 for r in selected]
            assert refs["hit1"] == sum(x == 1 for x in inv) / len(selected)
            assert refs["hit3"] == sum(x >= 1/3 for x in inv) / len(selected)
            assert abs(refs["mrr"] - sum(inv)/len(inv)) < 1e-12
    print("PASS extraction fixtures, unique transitions, denominators, raw rank metrics and all prefix replays:", n)


if __name__ == "__main__":
    main()
