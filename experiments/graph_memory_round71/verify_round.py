"""Verify the registered R71 evidence, reference comparisons, paper and optional full replays."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
def module(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE.parent/file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

archive = module("inventory_r71","graph_memory_round66/verify_round.py")
archive.HERE = HERE
archive.MANIFEST = HERE/"artifact-digests.json"
rec = archive.record

CHECKS = [
    "groups/study.py --verify", "groups/cover.py --verify", "rank_support/study.py --verify",
    "external/measure.py --verify", "external/audit.py --verify", "external_groups/measure.py --verify",
    "external_groups/audit.py --verify", "external_content/evaluate.py --verify", "external_content/check.py --verify",
    "external_content/exhaustive.py --verify", "groups_external/measure.py --verify",
    "groups_external/exhaustive.py --verify", "groups_external/timing.py --verify",
    "groups_dispatch/measure.py verify", "tree/run.py --verify", "tree/verify.py --verify", "prediction/predict.py --verify", "prediction/grade.py --verify", "prediction/check.py --verify",
    "adapt/forecast.py --verify", "adapt/score.py --verify", "adapt/audit.py --verify",
    "quality/check.py", "quality/safe_rank/predict.py", "quality/safe_rank/evaluate.py",
    "storage/audit_report.py", "demo/make.py --verify", "manuscript/proof_audit.py --verify",
    "manuscript/verify.py --verify",
]
SOLVER = ["solver/select71.py --verify","solver/score71.py --verify","solver/audit71.py --verify",
          "solver/heldout71.py --verify","solver/calibrate71.py --verify"]
MEDIA = ["demo/check.py --verify","demo_video/record_demo.py --verify","manuscript/verify.py --verify --render"]
SOURCES = ["tree/prepare.py --verify","next_read_external/prepare.py --verify","next_read_external/check.py --verify",
           "next_read_replication/replay.py --verify","external/extract.py --verify",
           "external_groups/project.py --verify","external_content/project2.py --verify"]

def replay(items):
    for cmd in items:
        script, *args = cmd.split()
        path = HERE/script
        p = subprocess.run([sys.executable,"-B","-X","utf8",path.name,*args], cwd=path.parent, capture_output=True)
        if p.returncode:
            raise RuntimeError(cmd+"\n"+(p.stdout+p.stderr).decode("utf-8","replace"))
        print("PASS",cmd,flush=True)

def crosscheck():
    data = rec("groups/results.json")["panels"]["lite"]["between_reads"]
    assert (data["possible"],data["guaranteed"],data["windows_set_changed"]) == (804,553,14)
    direct = rec("groups_external/results.json")
    assert [(direct[r]["counts"]["lost"], direct[r]["counts"]["gained"]) for r in ("3","4")] == [(145,6),(130,9)]
    checked = rec("groups_external/exhaustive.json")
    assert sum(x["group_masks"]+x["independent_masks"] for x in checked.values()) == 69924
    assert rec("tree/results.json")["leaves_with_contamination"]==2
    assert rec("rank_support/results.json")["scenes"]["lite/new guarantee"]["independent"]["present"] == [1,2,8]
    assert rec("external_content/exhaustive.json")["expanded"]["masks"] == 97520
    assert rec("groups_dispatch/results.json")["all"]["n"]==758
    assert rec("storage/control-results.json")["verified_orders"] == 7690
    solo = rec("solver/results.json")
    assert solo["n_model_calls"]==58 and [solo["full"][k] for k in ("disagreement","chronological","oracle_pair")]==[22,21,22]
    assert rec("quality/safe_rank/results.json")["lite"]["arms"]["linked"]["hit1"]==73
    base = rec("prediction/results.json")["external"]["strata"]["all"]
    assert [base["metrics"][m]["hit3"] for m in ("cap","raw")]==[197,202]
    base = rec("adapt/results.json")["run4"]["all"]
    assert [base["metrics"][m]["hit3"] for m in ("adaptive","gate","search_first")]==[214,201,226]
    for folder in ("prediction","adapt"):
        for path, digest in rec(folder+"/prediction-seal.json").items():
            assert archive.digest(HERE/path)==digest
    for path in ("quality/prediction-seal.json","quality/safe_rank/seal.json","solver/input-seal.json",
                 "solver/decision-seal.json","groups_dispatch/input-seal.json","external/seal.json","external_content/seal.json"):
        pairs = rec(path)
        directory = (HERE/path).parent
        for name, digest in pairs.get("files", pairs).items():
            assert archive.digest(directory/name)==digest, (path, name)
    paper = rec("manuscript/verification.json")
    assert len(paper["pages"])==4 and paper["paper_sha256"]==archive.digest(HERE/"manuscript/paper.pdf")
    for path, digest in paper["input_sha256"].items():
        assert archive.digest(HERE/path)==digest
    media = rec("demo_video/verification.json")
    assert media["decoded_full_file"] and media["file_sha256"]==archive.digest(HERE/"demo_video/walkthrough.mp4")
    assert media["html_sha256"]==archive.digest(HERE/"demo/grouped-replay.html")
    assert media["captions_sha256"]==archive.digest(HERE/"demo_video/captions.srt")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("seal","replay","solver","media","sources"):
        parser.add_argument("--"+flag,action="store_true")
    args = parser.parse_args()
    crosscheck()
    for flag, scripts in ((args.replay,CHECKS),(args.solver,SOLVER),(args.media,MEDIA),(args.sources,SOURCES)):
        if flag:
            replay(scripts)
    crosscheck()
    if args.seal:
        names = archive.inventory()
        assert "REPORT_RU.md" in names and "manuscript/paper.pdf" in names
        marks = {name:archive.digest(HERE/name) for name in names}
        archive.MANIFEST.write_bytes((json.dumps(marks,indent=2,sort_keys=True)+"\n").encode())
        archive.verify_links(names)
    else:
        marks=rec(archive.MANIFEST.name)
        assert all(archive.digest(HERE/name)==h for name,h in marks.items())
        if (HERE.parents[1]/".git").exists():
            assert sorted(marks)==archive.inventory()
        archive.verify_links(marks)
    print(f"Verified {len(marks)} archived artifacts.")

if __name__=="__main__":
    main()
