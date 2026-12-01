"""Remove benchmark outcomes before the forecasting process runs."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0, str(EXP / "graph_memory_round66/oko"))
import replay as oko
sys.path.insert(0, str(EXP / "graph_memory_round63/dense_transfer"))
import prepare as past

def build():
    common = oko.read(EXP / "graph_memory_round64/dispatch/base4-inputs.json.gz")
    manifests = {}
    for run in range(3):
        panel = {}
        for record in oko.originals(run):
            q = record["sample_id"]
            row = common[q]
            assert (record["repo"], record["base_commit"]) == (row["repo"], row["base"])
            paths = record["ranked_files"][:20]
            assert len(paths) == len(set(paths))
            panel[q] = {k: row[k] for k in ("repo", "base", "anchors")}
            panel[q]["paths"] = paths
        assert set(panel) == set(common) and len(common) == 345
        manifests[f"oko{run+1}"] = past.project(panel, past.read(past.HERE/"extra-history.json.gz"))
    return manifests

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    args = cli.parse_args()
    src = build()
    output = HERE/"oko-inputs.json.gz"
    if args.verify:
        assert src == past.read(output)
    else:
        past.write(output, src)
    print("Oko allowed-field projections", sha256(output.read_bytes()).hexdigest())
