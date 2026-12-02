"""Verify the sealed inventory and optionally recompute the recorded experimental results."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("archive_inventory",HERE.parent/"graph_memory_round66/verify_round.py")
archive=importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)
archive.HERE=HERE
archive.MANIFEST=HERE/"artifact-digests.json"
rec=archive.record


def crosscheck():
    src=rec("reachability/results.json")["swe"]["w16-k3"]
    assert (src["windows"],src["queries"],src["full_links"],src["winner_links"])==(283,4386,2815,1295)
    assert rec("suffix/audit.json")["enumerated_masks"]==69174
    assert sum(x["masks"] for x in rec("demo/enumeration.json").values())==8934
    stats=[c["counts"] for c in rec("witness/results.json").values()]
    assert sum(c["reachable_pairs"] for c in stats)==1387
    assert sum(c["strict_savings_vs_greedy"] for c in stats)==0
    assert rec("packed/results.json")["topics-64/all/bits"]["queries"]==14368
    sql=rec("archive/results.json")
    pinned=rec("archive/pinned-results.json")
    for corpus,stats in sql.items():
        assert stats["request_answer_sha256"]==pinned[corpus]["request_answer_sha256"]
    assert sum(x["requests"] for x in sql.values())==13810
    codec=rec("codec/results.json")["swe"]
    assert [codec[m]["db_bytes"] for m in ("raw","tagged","exceptions","answers_raw")]==[12288,12288,20480,24576]
    assert codec["tagged"]["overhead"]==17 and codec["tagged"]["marked_events"]==3
    assert rec("lossless/results.json")["swe"]["head_only"]["counts"]["wrong_sets"]==18
    transfer=rec("transfer/results.json")["swe-agent"]
    assert {s["db_bytes"] for s in transfer.values()}=={12288}
    assert transfer["tagged"]["overhead"]==7 and transfer["raw"]["all"]["n"]==126
    assert rec("transfer/inputs.json")["swe-agent"]["accepted_events"]==95
    assert rec("external/audit.json")["checked_rankings"]==1624
    assert rec("external/results.json")["groups"]["all"]["metrics"]["graph"]["hit3"]==15
    older=rec("quality/multi/results.json")["all"]["contrasts"]["path_history"]["Recall@10"]
    assert (older["wins"],older["losses"],older["ties"])==(0,3,57)
    for name in ("quality","quality/multi","expansion","solver","replication"):
        file="decision-seal.json" if name in ("replication","solver") else "seal.json"
        for p,h in rec(name+"/"+file).items():
            assert archive.digest(HERE/name/p)==h,(name,p)
    paired=rec("comparisons/paired/results.json.gz")["panel"]["hybrid_fusion"]["counts"]
    assert (paired["same_id"],paired["different_id"],paired["new_solver_equal_bytes"])==(83,16,83)
    new=rec("expansion/results.json")["all"]["contrast"]
    assert (new["graph-direct"]["wins"],new["graph-direct"]["losses"],new["graph-direct"]["ties"])==(2,2,35)
    assert round(new["direct-native"]["delta"]*100,2)==11.43
    small=rec("solver/results.json")
    assert small["n"]==16 and (small["totals"]["empty"]["full"],small["totals"]["recent"]["full"])==(11,12)
    full=rec("replication/sensitivity.json")["independent_full56"]
    assert full==dict(original=0,empty=44,recent=42,first_failure=44,contrastive=44,full=44)
    assert rec("replication/results.json")["physical_calls"]==210
    paper=rec("manuscript/verification.json")
    assert len(paper["pages"])==4 and paper["pdf_sha256"]==archive.digest(HERE/"manuscript/paper.pdf")
    movie=rec("walkthrough/verification.json")
    assert movie["decoded_full_file"] and movie["html_sha256"]==archive.digest(HERE/"demo/file-reachability.html")
    for name,key in (("walkthrough.mp4","file_sha256"),("captions.srt","captions_sha256")):
        assert archive.digest(HERE/"walkthrough"/name)==movie[key]


CHECKS=[
    ("reachability","audit.py"),("reachability","evaluate.py"),("reachability","transfer.py"),
    ("reachability","bench.py"),("suffix","audit.py"),("suffix","bench.py"),("packed","bench.py"),
    ("witness","run.py"),("witness","audit.py"),("witness","independent.cjs"),("archive","bench.py"),
    ("archive","bench.py","--pinned-reader"),("lossless","run.py"),("lossless","audit.py"),
    ("codec","bench.py"),("codec","edge_cases.py"),("codec","repeats.py"),("transfer","benchmark.py"),("transfer","check.py"),("external","audit.py"),("quality","forecast.py"),("quality/multi","build.py"),
    ("quality","grade.py"),("quality","audit.py"),("quality","diagnostics.py"),("expansion","expand.py"),
    ("expansion","score_release.py"),("expansion","recheck.py"),("demo","build.py"),("demo","check.js"),
    ("manuscript","verify.py"),("comparisons/paired","audit.py")
]
CONTROLLED_SOLVER=[
    ("solver","grade69.py"),("solver","audit69.py"),("solver","recheck69.py"),
    ("replication","score69.py"),("replication","score69.py","--audit"),("replication","sensitivity69.py")
]


def replay(items):
    for folder,script,*flags in items:
        cli=["node"] if script.endswith((".js",".cjs")) else [sys.executable,"-B","-X","utf8"]
        args=[] if folder=="comparisons/paired" else ["--verify"]
        done=subprocess.run([*cli,script,*args,*flags],cwd=HERE/folder,capture_output=True,encoding="utf-8",errors="replace")
        if done.returncode:
            raise RuntimeError(f"{folder}/{script}: {done.stderr}{done.stdout}")
        print(f"PASS {folder}/{script} {' '.join(flags)}",flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seal",action="store_true",help="Seal the staged Git inventory")
    cli.add_argument("--replay",action="store_true",help="Recompute from the archived experimental projections")
    cli.add_argument("--solver",action="store_true",help="Also fetch the pinned author's tests and execute frozen model edits")
    opts=cli.parse_args()
    crosscheck()
    if opts.replay:
        replay(CHECKS)
    if opts.solver:
        replay(CONTROLLED_SOLVER)
    if opts.seal:
        names=archive.inventory()
        assert "REPORT_RU.md" in names and "manuscript/paper.pdf" in names
        archive.verify_links(names)
        marks={n:archive.digest(HERE/n) for n in names}
        archive.MANIFEST.write_bytes((json.dumps(marks,indent=2,sort_keys=True)+"\n").encode())
    else:
        marks=rec(archive.MANIFEST.name)
        assert all(archive.digest(HERE/n)==h for n,h in marks.items())
        if (HERE.parents[1]/".git").exists():
            assert sorted(marks)==archive.inventory()
        archive.verify_links(marks)
    print(f"Verified {len(marks)} archived artifacts.")
