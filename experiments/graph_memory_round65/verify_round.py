"""Verify the round 65 Git inventory, research results, integrated demo, video and paper."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
MANIFEST=HERE/"artifact-digests.json"
old_file=HERE.parent/"graph_memory_round64/verify_round.py"
spec=importlib.util.spec_from_file_location("archive_verification",old_file)
archive=importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)
archive.HERE=HERE
archive.MANIFEST=MANIFEST
record,digest=archive.record,archive.digest


def check_codenib():
    results=record("codenib/results.json.gz")
    authors=record("codenib/official-audit.json")
    seal=record("codenib/seal.json")
    assert authors["parser_fixtures"]=="pass"
    shared=None
    for tag,native_r5 in (("base06",.498261),("base4",.514928)):
        files=record(f"codenib/{tag}-graded.json.gz")
        ranks=record(f"codenib/{tag}-ranks.json.gz")
        fields=results[tag]["groups"]["all"]
        assert files.keys()==ranks.keys() and len(files)==fields["n"]==345
        assert seal["pools"][tag]["ranks_sha256"]==digest(f"codenib/{tag}-ranks.json.gz")
        assert shared is None or shared==set(files)
        shared=set(files)
        checks=authors["checks"][tag]
        assert checks["full_rank_metrics"]==345*9*6 and checks["published_native_fields"]==345*4
        assert checks["max_rounding_error"]<=1e-6 and checks["queries"]==345
        for arm,metrics in fields["metrics"].items():
            for metric,stored in metrics.items():
                direct=sum(v["scores"][arm][metric] for v in files.values())/len(files)
                assert abs(direct-stored)<1e-12,(tag,arm,metric)
        assert abs(fields["metrics"]["native"]["Recall@5"]-native_r5)<1e-6
        assert round(fields["metrics"]["path_history_content"]["Recall@5"],6)==(
            .516039 if tag=="base06" else .541159)


def crosscheck():
    check_codenib()
    paper=record("manuscript/verification.json")
    assert paper["pages"]==4 and paper["pdf_sha256"]==digest("manuscript/paper.pdf")
    bugs=record("issue_read/results.json.gz")
    assert bugs["n"]==record("issue_read/audit.json")["queries"]==87 and bugs["projects"]==10
    for method,columns in paper["localization_table"].items():
        values=bugs["metrics"][method]
        for column,metric in zip(columns,("Recall@5","Recall@20","MRR"),strict=True):
            assert abs(float(column)-(values[metric] if metric=="MRR" else 100*values[metric]))<(
                .000051 if metric=="MRR" else .0051)
    reader=record("reader/results.json")
    seal=record("reader/seal.json")
    assert seal["answers"]==digest("reader/answers.jsonl") and seal["packs"]==digest("reader/packs.json")
    assert reader["corpus"]["arm_packs"]==record("reader/audit.json")["reconstructed_arm_choices"]==435
    assert reader["corpus"]["valid_uncached"]==seal["valid"]==166
    assert paper["reader_hits"]==[reader["metrics"][m]["hits"] for m in
                                  ("direct","direct_history","native","fixed_direct")]==[19,20,21,21]
    assert [reader["paired"]["direct_history-direct"]["counts"][x] for x in ("wins","losses","ties")]==[4,3,80]
    for cut,n,expected in (("development",528,[244,228,217,200]),("external",179,[99,94,78,72])):
        group=record("combined/"+cut+"-results.json")["cuts"]["all"]
        assert group["n"]==record("combined/audit.json")[cut]["queries"]==n
        numbers=[group["metrics"][k]["hit3"] for k in ("combined","search","imports","base")]
        assert numbers==expected and paper["navigation_counts"][cut][:5]==[n,*numbers]
    assert record("search/results.json")["accounting"]["n"]==record("navigation/results.json")["queries"]==528
    assert record("transfer/transfer-results.json.gz")["all"]["n"]==record("navigation/replication/results.json")["matched_transfer"]["matched"]==179
    storage=record("storage/results.json")
    transfer=record("storage/transfer/results.json")
    for folder,result in (("storage",storage),("storage/transfer",transfer)):
        assert result["sha256"]==digest(folder+"/measurements.json.gz")
    assert (storage["public"]["timed_answers"],storage["stress"]["timed_answers"],transfer["timed_exact_answers"])==(552000,12800,178176)
    for arm,columns in paper["serving_table"].items():
        for tag,col in zip(("base06","base4"),columns[:2],strict=True):
            val=storage["public"]["pools"][tag]["all"]["median_panel_ms"][arm]["median"]
            assert abs(val-float(col))<.00051
        if columns[2]!="---":
            cell=transfer["panels"]["disjoint"]["explicit"]["all"]
            assert cell["n"]==69 and abs(cell["panel_ms"][arm]["median"]-float(columns[2]))<.000051
    db=record("demo/check.json")
    ui=record("demo/ui-check.json")
    assert db["database_sha256"]==digest("demo/evidence.sqlite")
    assert db["unmodified_full_rankings"]==522 and db["withdrawal_subsets_checked"]==533
    video=record("walkthrough/verification.json")
    assert video["decoded_full_file"] and len(video["verified_scenes"])==10
    assert video["file_sha256"]==digest("walkthrough/walkthrough.mp4")
    assert video["ui"]["archive_sha256"]==digest("demo/first-read-memory.zip")
    states=video["ui"]["states"]
    assert [states[m]["rank"] for m in ("native","direct","history","withdraw")]==paper["live_positions"]["Mongoose/17"]==[810,3,5,812]
    assert [states[m]["top_three"] for m in ("combined","search","baseline","imports")]==ui["navigation_scores"]==[99,94,72,78]


def replay():
    checks=[
        ("issue_read","audit.py","--verify"),
        ("combined","audit.py","--verify"),
        ("storage","analyze.py","--verify"),
        ("storage/transfer","check.py","--verify"),
        ("reader","evaluate.py","--verify"),
        ("reader","audit.py","--verify"),
        ("demo","verify.py","--verify"),
        ("demo","package.py","--verify"),
        ("demo","check_ui.py","--verify"),
        ("walkthrough","record_demo.py","--verify"),
        ("manuscript","verify.py","--verify"),
    ]
    for folder,script,*args in checks:
        subprocess.run([sys.executable,"-B","-X","utf8",script,*args],cwd=HERE/folder,check=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    action=parser.add_mutually_exclusive_group()
    action.add_argument("--seal",action="store_true",help="Snapshot the fully staged round inventory.")
    action.add_argument("--crosscheck",action="store_true",help="Check numerical and artifact agreements without a manifest.")
    parser.add_argument("--replay",action="store_true",help="Re-execute local audits, browser/PDF and recording checks.")
    args=parser.parse_args()
    start=time.monotonic()
    crosscheck()
    if args.replay:
        replay()
    if args.crosscheck:
        print(f"Round 65 crosschecks passed ({time.monotonic()-start:.1f} s).")
        return
    if args.seal:
        names=archive.inventory()
        assert "verify_round.py" in names,"Stage round 65 artifacts before --seal."
        manifest={n:digest(n) for n in names}
        archive.check_links(manifest)
        MANIFEST.write_bytes((json.dumps(manifest,indent=2,sort_keys=True)+"\n").encode())
    else:
        manifest=record(MANIFEST.name)
        assert all(digest(n)==h for n,h in manifest.items()),"A tracked artifact differs from its stored SHA-256."
        if (HERE.parents[1]/".git").exists():
            assert sorted(manifest)==archive.inventory(),"Round 65 tracked inventory changed."
        archive.check_links(manifest)
    print(f"Round 65 verified {len(manifest)} artifacts ({time.monotonic()-start:.1f} s).")


if __name__=="__main__":
    main()
