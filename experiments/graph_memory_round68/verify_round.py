"""Verify the round inventory, frozen inputs, cross-experiment claims and optional offline recomputation."""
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
    weights=rec("weighted/audit.json")
    assert sum(x["certified_minima"] for x in weights.values())==6900
    assert sum(x["contract_cells"] for x in weights.values())==55200
    cal=rec("calibration/results.json")["base4"]
    assert round(cal["means"]["learned_graph"]["Recall@5"]*100,2)==53.45
    assert round(cal["means"]["path_history"]["Recall@5"]*100,2)==54.65
    assert cal["contrasts"]["learned_path"]["wins"]==8 and cal["contrasts"]["learned_path"]["losses"]==1
    for name,val in rec("calibration/seal.json")["sha256"].items():
        assert archive.digest(HERE.parent/name)==val,name
    for name,val in rec("solver/seal.json")["files"].items():
        assert archive.digest(HERE/"solver"/name)==val,name
    agents=rec("solver/results.json")
    for label,arm in agents["summary"].items():
        assert arm["n"]==11 and arm["solved"]==4 and arm["located"]==6
        assert rec("solver/complete_suite.json")["summary"][label]["complete_all"]==3
    assert rec("solver/public_replay.json")["physical_keys"]==90
    single=rec("incidence/claude/results.json")["panels"]["retained"]["methods"]
    both=rec("archive/projection-results.json")["Claude-Code-retained"]
    assert [single[label]["stored_slots"] for label in ("full","winner_union","minimum")]==[574,182,177]
    assert [both["methods"][label]["stored_edges"] for label in ("full","winner_union","joint")]==[669,206,201]
    output=rec("output_only/results.json")["Claude-Code-retained"]
    assert output["methods"]["greedy"]["edges"]==output["methods"]["output_min"]["edges"]==201
    assert both["counts"]["states_with_cold"]==32
    sql=rec("sql_index/results.json")
    assert sql["states"]==528 and sql["requests"]==5856
    assert [sql["plans"][k]["file_bytes"] for k in ("packed_full","packed_minimum","material_packed")]==[36864,36864,49152]
    assert sql["plans"]["packed_minimum"]["payload"]["edges"]==both["methods"]["joint"]["stored_edges"]
    stream=rec("append/results.json")["Claude_retained"]["scopes"]["versions"]
    assert stream["address_union_probes"]==94 and stream["blind_union_failed"]==6 and stream["address_union_any_errors"]==0
    hot=rec("directory/results.json")["panels"]["Claude_retained"]
    hybrid=rec("directory/hybrid-results.json")["panels"]["Claude_retained"]["adaptive"]
    assert hot["full_hot"]["hot_bytes"]==638 and (hybrid["probes"],hybrid["bytes"],hybrid["cold_links"])==(3,533,1)
    assert rec("transfer_plan/results.json")["hit1"]["at_least_two"]["n"]==0
    external=rec("transfer_plan/mimo/results.json")["withdrawal"]
    assert (external["prefix_changed"],external["with_reserve"],external["distinct_views"]["changes"])==(61,135,8)
    depth=rec("depth/results.json")["base4"]
    assert depth["n"]==181 and depth["strongest_observed_simple"]==["prefix_history"]
    assert round(depth["mean"]["prefix_history"]["Recall@10"]*100,2)==73.16
    assert depth["mean"]["prefix_history"]["Recall@5"]==depth["mean"]["path_history"]["Recall@5"]
    paper=rec("manuscript/verification.json")
    assert len(paper["pages"])==4 and paper["files_sha256"]["paper.pdf"]==archive.digest(HERE/"manuscript/paper.pdf")
    view=rec("demo/node-check.json")
    assert sum(p["compact_matches"] for p in view["panels"].values())==4600
    assert view["sha256"]==archive.digest(HERE/"demo/search-event-memory.html")
    video=rec("walkthrough/verification.json")
    assert video["html_sha256"]==view["sha256"] and video["decoded_full_file"]
    assert video["file_sha256"]==archive.digest(HERE/"walkthrough/walkthrough.mp4")
    assert video["captions_sha256"]==archive.digest(HERE/"walkthrough/captions.srt")


def replay():
    checks=[
        ("weighted","audit.py","--verify"), ("weighted","measure.py","--verify"), ("weighted","packed.py","--verify"),
        ("calibration","audit.py","--verify"), ("calibration","cuts.py","--verify"),
        ("event_retraction","evaluate.py","--verify"), ("event_retraction","audit.py","--verify"),
        ("event_retraction","evaluate.py","--directory","claude","--verify"),
        ("event_retraction","audit.py","--directory","claude","--verify"),
        ("incidence","measure.py","--verify"), ("incidence","check.py","--verify"),
        ("incidence","measure.py","--bank","../event_retraction/claude/bank.json.gz","--out","claude","--verify"),
        ("incidence","check.py","--folder","claude","--verify"),
        ("archive","project.py","--verify"), ("archive","check_projection.py","--verify"), ("archive","gate.py","--verify"),
        ("output_only","run.py","--verify"), ("output_only","audit.py","--verify"),
        ("append","replay.py","--verify"), ("append","audit.py","--verify"), ("append","bounded.py","--verify"),
        ("directory","run.py","--verify"), ("directory","hybrid.py","--verify"),
        ("sql_index","bench.py","--verify"), ("sql_index","diagnostics.py","--verify"),
        ("transfer_plan","score.py","--verify"), ("transfer_plan","verify.py"), ("transfer_plan","verify.py","mimo"),
        ("depth","forecast.py","--verify"), ("depth","audit.py","--verify"), ("manuscript","verify.py","--verify"),
        ("demo","build.py","--verify"), ("demo","check.js","--verify"),
    ]
    for folder,script,*args in checks:
        cli=["node"] if script.endswith(".js") else [sys.executable,"-B","-X","utf8"]
        p=subprocess.run([*cli,script,*args],cwd=HERE/folder,capture_output=True,encoding="utf-8",errors="replace")
        if p.returncode:
            raise RuntimeError(f"{folder}/{script}: {p.stderr}{p.stdout}")
        print(f"PASS {folder}/{script}",flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seal",action="store_true")
    cli.add_argument("--replay",action="store_true")
    args=cli.parse_args()
    crosscheck()
    if args.replay:
        replay()
    if args.seal:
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
