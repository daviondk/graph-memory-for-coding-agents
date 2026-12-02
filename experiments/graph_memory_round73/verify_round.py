"""Verify the frozen R73 evidence; opt in to deterministic replays, browser checks and CPU grading."""
import argparse
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

HERE=Path(__file__).resolve().parent
MANIFEST=HERE/"artifact-digests.json"
LOCAL=(
    "position/panel.py","position/evaluate_position.py","position/timing.py",
    "bitmap/select_bitmap.py","bitmap/study_bitmap.py","bitmap_external/cohort_external.py",
    "bitmap_external/measure_external.py","bitmap_external/audit_external.py",
    "prior/study.py","prior/width_two.py","prior/rrf.py",
    "online/select_data.py","online/forecast_online.py","online/grade_online.py","online/audit.py",
    "robust_read/predict_reads.py","robust_read/grade_reads.py","robust_external/roster.py",
    "robust_external/forecast.py","robust_external/score.py","robust_external/audit_ext.py",
    "explain/audit_explanations.py","probe/select_probe.py","probe/probe_study.py",
    "decay_reads/synthetic.py","decay_reads/study_reads.py","decay_reads/audit_reads.py",
    "decay_sql/study.py","decay_sql/singleton.py","decay_sql/audit.py",
    "decay_cover/study_cover.py","decay_cover/audit_cover.py","paper/verify.py",
)
MEDIA=("service/verify.py --render","explain/check_interface.py --render","paper/verify.py --render","video/record_demo.py")
SOLVER=("executable/sources.py","executable/grade.py","executable/audit.py")


def read(rel):
    p=HERE/rel
    raw=p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix==".gz" else raw)


def checksum(p):
    return sha256(p.read_bytes()).hexdigest()


def inventory():
    raw=subprocess.check_output(["git","ls-files","-z","--","."],cwd=HERE)
    return sorted(v.decode() for v in raw.split(b"\0") if v and v.decode()!=MANIFEST.name)


def check_links(files, sealing=False):
    for f in files:
        p=HERE/f
        if p.suffix!=".md":
            continue
        for match in re.finditer(r"\[[^\]\n]+\]\(([^()\s]+)\)",p.read_text("utf-8-sig")):
            url=unquote(match[1].split("#")[0])
            if url and "://" not in url and not url.startswith("mailto:"):
                if sealing and (p.parent/url).resolve()==MANIFEST:
                    continue
                assert (p.parent/url).exists(),(f,url)


def combined():
    cells=read("position/audit-summary.json")["cells"]
    assert sum(c["queries"] for c in cells.values())==20251
    assert sum(c["reachable"] for c in cells.values())==3716
    bm=read("bitmap/audit.json")["totals"]
    ex=read("explain/summary.json")
    assert sum(ex["status"].values())==bm["addresses"]==30071
    assert ex["status"]["already_second"]+ex["status"]["changeable"]==bm["reachable"]==5595
    assert ex["status"]["changeable"]-ex["counts"]["saved_changes"]["0"]==2127
    assert bm["worlds"]==167444 and bm["second_exists"]==166948
    assert read("explain/interface-verification.json")["default_minimum_locks"]==4
    assert read("bitmap_external/verification.json")["real_worlds_verified_with_fraction"]==3124
    assert read("prior/width-two.json")["queries"]==18996
    assert read("service/verification.json")["catalog"]["session"]==308
    assert read("probe/summary.json")["worlds"]==4228
    for p,out in (("paper/paper.pdf",read("paper/verification.json")["pdf_sha256"]),
                  ("video/walkthrough.mp4",read("video/verification.json")["file_sha256"])):
        assert checksum(HERE/p)==out
    for panel,n,world,decay in [("moatless",396,213,214),("codestory",427,258,259)]:
        src=read("robust_external/results.json")[panel]["overall"]
        assert (src["n"],src["modes"]["world"]["h1"],src["modes"]["decay"]["h1"])==(n,world,decay)
    live=read("online/results.json")["panels"]["new"]
    assert [live["metrics"][m]["hit1"] for m in ("typed","promoted","adaptive")]==[213,228,228]
    d=read("decay_reads/results.json")
    assert d["n"]==1811 and d["matched_outputs"]==21732
    assert [d["totals"]["ordered1"][s]["addresses"] for s in ("full","singleton","universal","width")]==[21707,5425,4383,4151]
    sql=read("decay_sql/results.json")
    assert sql["archive"]["actions"]==d["n"] and sql["archive"]["snapshots"]==1621
    assert sql["cases"]["all/1"]["blob_bounds"]["totals"]["payload_bytes"]==26651
    assert read("decay_sql/singleton.json")["plans"]["select_singleton"]["payload_bytes"]==44207
    cover=read("decay_cover/results.json")
    assert cover["read_calls"]==36220 and cover["build_calls"]==20
    assert [cover["wire"][p]["bytes"] for p in ("baseline","action_hint","answer")]==[44207,7549,1724]
    ext=read("external_reference/receipt.json")
    assert ext["vibe"]["seeds"]==444 and ext["vibe"]["net_seeds"]==9
    assert [ext["swe"]["rules"][s]["top1"]["selected"] for s in ("first","last","any")]==[76,74,76]
    assert ext["rem"]["resolved"]=={"REM":82,"No memory":74} and ext["rem"]["total"]==297
    gemma=ext["gemma"]["panels"]["all"]
    assert [gemma[k] for k in ("n","none","recap","wins","losses")]==[98,48,47,6,7]
    solve=read("executable/results.json")
    assert solve["usage"]["physical"]==81 and all(v["all_hidden"]==14 for v in solve["metrics"].values())
    assert solve["metrics"]["nearby_pair"]["hidden_pass"]==114 and solve["metrics"]["empty"]["hidden_pass"]==110


def replay(commands):
    for command in commands:
        part,*options=command.split()
        script=HERE/part
        run=subprocess.run([sys.executable,"-B","-X","utf8",script.name,*options,"--verify"],cwd=script.parent,
                           stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if run.returncode:
            raise RuntimeError(command+"\n"+run.stdout.decode("utf8","replace")[-3600:])
        print("PASS",command,flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for flag in ("seal","replay","media","solver","references","check-only"):
        parser.add_argument("--"+flag,action="store_true")
    args=parser.parse_args()
    combined()
    jobs=[]
    if args.replay:
        jobs.extend(LOCAL)
    if args.media:
        jobs.extend(MEDIA)
    if args.solver:
        jobs.extend(SOLVER)
    if args.references:
        jobs.append("external_reference/check_reference.py")
    replay(jobs)
    if args.check_only:
        print("Verified cross-experiment evidence;",len(jobs),"replay commands")
        return
    if args.seal:
        files=inventory()
        assert "REPORT_RU.md" in files and "verify_round.py" in files
        check_links(files,sealing=True)
        MANIFEST.write_bytes((json.dumps({f:checksum(HERE/f) for f in files},indent=2,sort_keys=True)+"\n").encode())
    else:
        tracked=read(MANIFEST.name)
        assert all(checksum(HERE/f)==h for f,h in tracked.items())
        if (HERE.parents[1]/".git").exists():
            assert sorted(tracked)==inventory()
        check_links(tracked)
    print("Verified",len(read(MANIFEST.name)),"files;",len(jobs),"replay commands")


if __name__=="__main__":
    main()
