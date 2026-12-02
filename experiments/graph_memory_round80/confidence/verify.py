"""Rebuild blind predictions and validate observed-read joins against the R79 source graph."""
from collections import defaultdict
from statistics import mean
import sys

from grade import grade
from predict import HERE, R79, load, predict


def verify():
    predict(True)
    grade(True)
    sys.path.insert(0, str(R79))
    from check import trees
    raw = trees()
    scored = load(HERE / "scores.json.gz")["unique"]
    target_rows = load(R79 / "reads.json.gz")
    forecasts = {(r["family"],r["uid"]): {tuple(x["node"]):x for x in r["rows"]}
                 for r in load(HERE / "predictions.json.gz")}
    for r in target_rows:
        tree = raw[r["family"],r["uid"]]
        assert set(tree) == forecasts[r["family"],r["uid"]].keys()
        observed = {k:n["action"][1] for k,n in tree.items() if n["action"] and n["action"][0]=="r"}
        assert observed == {tuple(a["node"]):a["target"] for a in r["reads"]}
    all_correct = defaultdict(lambda: defaultdict(list))
    for r in scored:
        f, t = r["family"], r["uid"]
        for arm, selected in r["arms"].items():
            path = "last" if arm.startswith("Last") else "leader"
            for sect, node, saved in selected:
                k = sect,node
                right = forecasts[f,t][k][path] == raw[f,t][k]["action"][1]
                assert int(right) == saved
                all_correct[arm][t].append(right)
    report = load(HERE / "results.json")["unique"]["all"]
    for arm, groups in all_correct.items():
        metrics = report["arms"][arm]
        assert sum(len(h) for h in groups.values()) == metrics["slots"]
        assert sum(sum(h) for h in groups.values()) == metrics["hits"]
        assert abs(mean(mean(h) for h in groups.values()) - metrics["task_mean"]) < 1e-12
    assert len(raw) == 68 and len({u for f,u in raw}) == 52
    print("Validated every R79 read label, graph-node coverage and every primary-population prediction/score.")


if __name__ == "__main__":
    verify()
