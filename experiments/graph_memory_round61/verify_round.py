"""Verify published contrasts, local reference links, demo data, and the tracked-file manifest."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import subprocess
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
SEAL="artifact-digests.json"


def read(name):
    return json.loads((HERE/name).read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def metrics():
    st=read("frontier/results.json")["total"]["frontier"]
    assert (st["queries"],st["wire"])==(485,14314)
    strict=read("frontier_cache/results.json")
    transfer=read("frontier_cache/transfer-results.json")
    buffered=read("frontier_buffer/results.json")
    summary=strict|transfer
    assert [summary["r60/1024/"+m]["totals"]["wire"] for m in
            ("known","per_partner","lexicographic","full_map")]==[8612,7447,6939,9147]
    panels=("r60","r59","replication","seed_pair")
    assert sum(summary[f"{g}/0/stateless"]["totals"]["queries"] for g in panels)==3269
    for g in panels:
        for cap in (1024,4096):
            def wire(method,width):
                return buffered[f"{g}/{cap}/{method}/{width}"]["total"]["wire"]
            assert wire("lexicographic",8)==summary[f"{g}/{cap}/lexicographic"]["totals"]["wire"]
            assert wire("lexicographic",12)<summary[f"{g}/{cap}/full_map"]["totals"]["wire"]
            for width in (8,12,16,32):
                assert wire("lexicographic",width)<wire("known",width)
    assert [buffered[f"r60/1024/lexicographic/{w}"]["total"]["wire"] for w in (8,12,16,32)]==[6939,6284,6191,8170]
    assert read("frontier_proof/frames-audit.json")["counts"]["checked_roundtrips"]==8521
    static = read("frontier_observed/results.json")
    assert static["exact_checks"] == 1122
    assert [static["summary"][m]["wire"] for m in ("False/0/stateless","False/1024/memo_frontier","False/1024/per_partner")] == [917,360,360]
    wall = read("latency/results.json")
    for mode,calls,payload,ms in (("full",171,9147,619.5),("lex8",234,6939,737.7),("lex12",188,6284,625.9),("lex16",167,6191,579.3)):
        rows = [wall[f"{rep}/2/{mode}"] for rep in range(3)]
        assert all((v["calls"],v["app_bytes"]) == (calls,payload) for v in rows)
        assert round(median(v["online_ns"] for v in rows)/1e6,1) == ms
    assert read("frontier_buffer/audit.json")["checked"] == dict(physical_replays=576,read_positions=78456,rpc=42706)
    for path,expected in [("search_memory",(265,109,132,126,153)),("search_transfer",(149,47,57,74,88))]:
        panel=read(path+"/results.json")["panels"]["all"]
        m=panel["methods"]
        assert (panel["n"],m["mru"]["hit1"],m["immediate"]["hit1"],m["mru"]["hit3"],m["immediate"]["hit3"])==expected
    f=read("faults/results.json")["r60/B"]
    assert [f["1024/half/"+m]["payload"] for m in ("count","hybrid")]==[13619,9929]
    assert read("faults/within-read-summary.json")["counters"]["posting_bytes_avoided_same_state"]==3841
    h=read("resume_horizon/results.json")["all/all"]["8"]["total"]
    assert (h["cold"],h["ram"],h["durable"],h["ever_break_even"])==(85251,77511,112361,0)
    z=read("reading/results.json")["scenarios"]["source/30"]
    assert [(z[m]["hits"],z[m]["tokens"]) for m in ("adaptive","fixed_cv")]==[(66,77254),(69,58316)]
    assert read("reading/published-counts.json")["ours_with_end_to_end_solver_outcome"]==0


def assets():
    with ZipFile(HERE/"release/candidate.zip") as archive:
        assert archive.testzip() is None
        for n,d in read("release/verification.json")["members"].items():
            assert sha256(archive.read(n)).hexdigest()==d
    assert read("release/verification.json")["interventions"]==69
    assert digest(HERE/"walkthrough/walkthrough.mp4")==read("walkthrough/verification.json")["file_sha256"]
    paper = read("manuscript/verification.json")
    assert len(paper["pages"]) == 4 and len(paper["links"]) >= 6
    for name,value in paper["artifacts"].items():
        assert digest(HERE/"manuscript"/name) == value
    for p in [*HERE.rglob("*.md"),REPO/"docs/progress-report-r61.md"]:
        if "__pycache__" in p.parts:
            continue
        for dest in re.findall(r"\[[^\]\n]+\]\(([^)\s]+)\)",p.read_text(encoding="utf-8-sig")):
            if "://" in dest or dest.startswith(("#","mailto:")):
                continue
            assert (p.parent/dest.split("#",1)[0]).exists(), (str(p.relative_to(REPO)),dest)


def manifest(write):
    names=subprocess.check_output(["git","ls-files","-z","--","."],cwd=HERE).decode().split("\0")
    manifest={n:digest(HERE/n) for n in sorted(names) if n and n!=SEAL}
    assert len(manifest)>=170
    if write:
        (HERE/SEAL).write_bytes((json.dumps(manifest,indent=2)+"\n").encode())
    else:
        assert manifest==read(SEAL)
    print(len(manifest),"tracked artifacts", "sealed" if write else "verified")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--seal",action="store_true")
    p.add_argument("--manifest",action="store_true")
    args=p.parse_args()
    metrics()
    assets()
    if args.seal or args.manifest:
        manifest(args.seal)
    print("Verified the study contrasts, links, archived video and SQLite demonstration.")
