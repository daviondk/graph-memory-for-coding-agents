"""Verify the round inventory and agreements among independent scoring, storage and demo records."""
import argparse
import gzip
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
MANIFEST=HERE/"artifact-digests.json"
spec=importlib.util.spec_from_file_location("archive",HERE.parent/"graph_memory_round66/verify_round.py")
archive=importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)
archive.HERE=HERE
archive.MANIFEST=MANIFEST


def record(relative):
    data=(HERE/relative).read_bytes()
    if relative.endswith(".gz"):
        data=gzip.decompress(data)
    return json.loads(data)


def digest(relative):
    return sha256((HERE/relative).read_bytes()).hexdigest()


def crosscheck():
    cohort=record("unseen/results.json")
    all_tasks=cohort["scopes"]["all"]
    counts=[all_tasks["metrics"][m]["hit3"] for m in ("base","imports","search","combined","placebo")]
    assert counts==[90,86,105,101,104] and all_tasks["n"]==175
    assert cohort["total_issues"]==55 and cohort["issues_with_targets"]==41
    assert record("admission/audit.json")["score_cells_verified"]==60375
    solver=record("solver/results.json")
    assert solver["n"]==15 and [solver["summary"][m]["solved"] for m in ("names","recent","linked")]==[7,7,5]
    assert record("solver/audit.json")["physical"]["physical_calls"]==64
    for name,value in record("solver/seal.json")["files"].items():
        assert digest("solver/"+name)==value,name
    storage=record("timeline/results.json")["R67-fresh"]
    assert storage["states"]==2481
    assert [storage["costs"][p]["rows"] for p in ("snapshots","whole","channels")]==[2481,300,582]
    asserts=record("projection/results.json.gz")["R67-fresh-3"]
    assert [asserts[p]["entries"] for p in ("full","cap","joint_only","local","reuse","optimal")]==[489,402,358,381,381,381]
    assert asserts["full"]["entries"]*4==storage["costs"]["whole"]["blob_bytes"]
    assert asserts["joint_only"]["inexact_steps"]==14 and asserts["reuse"]["inexact_steps"]==0
    assert record("projection/shape-results.json")["R67-fresh-3"]["normalized_cache_keys"]==21
    qa=record("demo/qa.json")
    assert qa["rendered_decisions"]==3186 and qa["verified_target_and_first_five"]
    assert qa["bundle_sha256"]==digest("demo/first-read-memory.zip")
    paper=record("manuscript/verification.json")
    assert paper["pages"]==4 and paper["pdf_sha256"]==digest("manuscript/paper.pdf")
    for mode in ("full","joint_only","reuse"):
        assert paper["timeline"]["projection"][mode]["entries"]==asserts[mode]["entries"]
    video=record("walkthrough/verification.json")
    assert video["decoded_full_file"] and video["file_sha256"]==digest("walkthrough/walkthrough.mp4")
    assert video["captions_sha256"]==digest("walkthrough/captions.srt")


def replay():
    checks=[
        ("unseen","evaluate.py","--verify"),
        ("admission","audit.py","--verify"),
        ("topk","run.py","--verify"),
        ("timeline","bench.py","--verify"),
        ("projection","run.py","--verify"),
        ("projection","shape_test.py","--verify"),
        ("projection","independent.py","--verify"),
        ("solver","audit.py"),
        ("demo","package.py","--verify"),
        ("manuscript","verify.py","--verify"),
    ]
    for folder,script,*args in checks:
        p=subprocess.run([sys.executable,"-B","-X","utf8",script,*args],cwd=HERE/folder,
                         encoding="utf-8",text=True,capture_output=True)
        if p.returncode:
            raise RuntimeError(f"{folder}/{script}: {p.stderr}{p.stdout}")
        print(f"PASS {folder}/{script}",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal",action="store_true")
    parser.add_argument("--replay",action="store_true")
    args=parser.parse_args()
    crosscheck()
    if args.replay:
        replay()
    if args.seal:
        names=archive.inventory()
        assert "REPORT_RU.md" in names and "walkthrough/walkthrough.mp4" in names
        archive.verify_links(names)
        marks={name:digest(name) for name in names}
        MANIFEST.write_bytes((json.dumps(marks,indent=2,sort_keys=True)+"\n").encode())
    else:
        marks=record(MANIFEST.name)
        assert all(digest(n)==h for n,h in marks.items())
        if (HERE.parents[1]/".git").exists():
            assert sorted(marks)==archive.inventory()
        archive.verify_links(marks)
    print(f"Verified {len(marks)} archived artifacts.")


if __name__=="__main__":
    main()
