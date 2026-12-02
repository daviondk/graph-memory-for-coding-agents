"""Replay each local step. --upstream additionally checks pinned input files and author code."""
import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path
from statistics import mean

from common import ARCHIVE, DATA, HERE, filehash, read


def literal(upstream):
    labels, predictions, results = read("labels.json.gz"), read("predictions.json.gz"), read("results.json.gz")
    author = None
    if upstream:
        path = HERE.parents[1] / "sota_round/dretr/upstream/eval_utils.py"
        assert filehash(path) == "c98b8d1096877a15aa755c9de44fe33c195298466a2eb6f3c0f9f6bde8c72349"
        spec = importlib.util.spec_from_file_location("longmemeval_eval", path)
        author = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(author)
        if not hasattr(author.np, "asfarray"):
            # NumPy 2 removed this NumPy 1 spelling; the author's recall functions are unmodified.
            class NumpyCompatibility:
                asfarray = staticmethod(lambda a: author_array.asarray(a, dtype=float))
                def __getattr__(self, k):
                    return getattr(author_array, k)
            author_array = author.np
            author.np = NumpyCompatibility()
    cells = 0
    for target in ("declared", "user"):
        for k in (3, 5):
            details = []
            for pred, lab in zip(predictions, labels, strict=True):
                if lab["abs"] or not lab[target]:
                    continue
                run = pred[str(k)]
                correct = lab[target]
                hits = {}
                for name, slate in run["arms"].items():
                    indicators = [doc in slate for doc in correct]
                    scores = (all(indicators), any(indicators), mean(indicators))
                    if author:
                        ids = list(range(1 + max(correct + slate)))
                        aa, al, _ = author.evaluate_retrieval(slate, correct, ids, k)
                        assert (al, aa) == scores[:2]
                    hits[name] = scores
                    cells += 1
                fixed = run["arms"]["Open"][:-1]
                upper = any(all(t in fixed + [other] for t in correct) for other in run["reserve"])
                details.append((lab, hits, upper))
            for part in ("all", "dev", "test"):
                records = [r for r in details if part == "all" or r[0]["split"] == part]
                reported = results[target][str(k)][part]
                assert len(records) == reported["n"] and sum(r[2] for r in records) == reported["reserve_oracle"]
                for name, saved in reported["methods"].items():
                    measured = [r[1][name] for r in records]
                    found_all, found_any, fractions = zip(*measured)
                    assert (sum(found_all), sum(found_any), mean(fractions)) == (
                        saved["all"], saved["any"], saved["mean_fraction"])
    return cells


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--upstream", action="store_true")
    cli.add_argument("--data", type=Path, default=DATA)
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    args = cli.parse_args()
    if not __debug__:
        raise RuntimeError("Run without -O so integrity checks are enabled")
    def run(script, *arguments):
        subprocess.run([sys.executable, "-B", str(HERE / script), "--verify", *map(str, arguments)], check=True)
    if args.upstream:
        run("prepare.py", "--data", args.data, "--archive", args.archive)
        run("labels.py", "--data", args.data)
    run("predict.py")
    run("grade.py")
    print("Independently checked", literal(args.upstream), "question/arm/budget/gold-definition cells")

