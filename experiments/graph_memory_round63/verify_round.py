"""Verify the sealed artifact inventory, local report links, and cross-study invariants."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
MANIFEST = HERE/"artifact-digests.json"


def record(rel):
    p = HERE/rel
    data = p.read_bytes()
    if p.suffix == ".gz":
        data = gzip.decompress(data)
    return json.loads(data)


def hash_file(path):
    return sha256(path.read_bytes()).hexdigest()


def tracked():
    result = subprocess.check_output(["git","ls-files","-z","--","."],cwd=HERE)
    return sorted(x.decode() for x in result.split(b"\0") if x and x.decode()!=MANIFEST.name)


def linked_files(files):
    for name in files:
        p = HERE/name
        if p.suffix != ".md":
            continue
        for match in re.finditer(r"\[[^\]\n]+\]\(([^\s()]+)\)", p.read_text(encoding="utf-8-sig")):
            target = unquote(match[1].split("#")[0])
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            assert (p.parent/target).exists(), (name,target)


def crosscheck():
    data = record("panel/panel.json")
    assert hash_file(HERE/"panel/events.json.gz")==data["archive_sha256"]
    assert data["totals"]["post_dense"]==238 and data["totals"]["transitions"]==1515
    ranks = record("dense_transfer/results.json.gz")["overall"]
    assert ranks["n"]==287 and ranks["coverage"]["positive_candidate_signal"]==94
    assert len(record("dense_transfer/reference.json")["groups"])==7
    path = record("path_control/results.json.gz")["overall"]
    assert path["n"]==287 and path["projects"]==25
    for left,right in (("native","native"),("count","history")):
        values,other = ranks["stats"][left],path["means"][right]
        assert values.keys()==other.keys()
        assert all(abs(values[m]-other[m]) < 1e-14 for m in values)
    assert round(100*path["means"]["path_history"]["Recall@5"],2)==36.77
    assert path["effects"]["path_history-path"]["win"]==12
    assert path["effects"]["path_history-path"]["loss"]==0
    direct = record("case_view/results.json")["counts"]
    assert direct["queries"]==287 and direct["individual_retractions"]==280
    assert direct["benefiting_queries"]==path["effects"]["path_history-path"]["win"]
    assert direct["benefits_erased_by_any_one"]==6
    transfer = record("model_transfer/results.json.gz")["summary"]["all_six"]["overall"]
    assert len(transfer["models"])==6 and transfer["n"]==287
    assert round(100*transfer["effects"]["fanout-native"]["query"],2)==3.26
    strong = record("codenib/results.json.gz")
    assert strong["matched_native_cells"]==2760 and max(strong["max_native_cell_error"].values()) < 1e-6
    comparison = strong["summaries"]["overall"]
    assert comparison["n"]==345 and round(100*comparison["metrics"]["native"]["Recall@5"],2)==51.49
    assert round(100*comparison["metrics"]["path_history"]["Recall@5"],2)==54.07
    assert record("codenib/scorer-audit.json")["cells"]==17250
    assert record("codenib/source_audit/full-archive-audit.json")["all_publisher_digests_exact"]
    randomization = record("path_random/results.json")["query_weighted"]
    assert randomization["n_ge"]==0 and randomization["mc_p_right"]==0.001
    assert abs(randomization["observed"]-path["means"]["path_history"]["Recall@5"]) < 1e-14
    native = record("external/results.json")["all58"]
    assert native["n"]==58 and native["repos"]==10
    assert sum(record("external/author-audit.json")["checks_by_query_source_arm_budget"].values())==3132
    sqlite = record("slots/fresh-results.json")["totals"]
    assert [sqlite["fresh/"+name]["read_primary_bytes"] for name in ("predicate","split","dense_join","split_join")]==[8301,8098,6505,6505]
    assert record("signatures/results.json")["totals"]["signatures"]["positive"]["blob_bytes"]==4800
    views = record("views/fresh-results.json")["panels"]["fresh"]
    assert (views["adaptive"], views["pattern"], views["column"])==(7450,7844,7656)
    assert record("views/delta-results.json")["total"]["objectives_4"]==6995
    assert record("views/audit-results.json")["checked"]["calls"]==21090
    assert record("demo/verification.json")["rank_lists_checked"]==108


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal",action="store_true",help="Write a manifest after staging the complete round.")
    parser.add_argument("--replay",action="store_true",help="Run the independent offline replay checks.")
    args = parser.parse_args()
    crosscheck()
    if args.replay:
        audits = [
            ("panel","schedule.py"),("slots","slots.py"),("slots","audit.py"),
            ("signatures","audit.py"),("views","audit.py"),("views","delta.py"),
            ("fanout","empirical_optimum.py"),("dense_transfer","audit.py"),
            ("path_control","audit.py"),("model_transfer","audit.py"),("case_view","replay.py"),
            ("external","evaluate.py"),("external","cost_evaluate.py"),
            ("path_random","evaluate.py"),("path_random","audit.py"),("codenib","evaluate_codenib.py")]
        for folder,script in audits:
            subprocess.run([sys.executable,"-B",script,"--verify"],cwd=HERE/folder,check=True)
    if args.seal:
        files=tracked()
        manifest={n:hash_file(HERE/n) for n in files}
        MANIFEST.write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    else:
        manifest=record(MANIFEST.name)
        assert all(hash_file(HERE/n)==h for n,h in manifest.items())
        if (HERE.parents[1]/".git").exists():
            assert sorted(manifest)==tracked(), "unsealed tracked file"
    linked_files(manifest)
    print("Round verified:",len(manifest),"sealed files.")


if __name__=="__main__":
    main()
