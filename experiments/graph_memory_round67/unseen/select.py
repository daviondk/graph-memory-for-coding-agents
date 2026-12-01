"""Select unseen issue IDs from official metadata and object indices, before opening any trajectories."""
import argparse
import csv
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round65/transfer"))
from select_cohort import MODELS, pattern

D = Path("D:/CodexResearch")
WORK = D/"x20-bench-workspace/work"
PARQUET = WORK/"graph_memory_round3/real_swe/official_verified.parquet"
MAPPING = WORK/"sota_round/swe_context/evaluation_library.csv"
OLD3 = WORK/"graph_memory_round3/real_swe/selection.json"
SOURCE = D/"x20-anchor-transfer"
CAP = 12
MAXIMUM = 84


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def select():
    import pyarrow.parquet as pq
    old = {
        "r61_dev": {r["instance_id"] for r in csv.DictReader(MAPPING.read_text("utf-8-sig").splitlines())},
        "r65_transfer": set(json.loads((EXP/"graph_memory_round65/transfer/cohort.json").read_bytes())["tasks"]),
        "r16": set(json.loads((EXP/"graph_memory_round16/anchor_transfer/cohort.json").read_bytes())["tasks"]),
        "r3": {r["instance_id"] for r in json.loads(OLD3.read_bytes())}}
    old_ids = set.union(*old.values())
    filters = [pattern(EXP/"graph_memory_round16/anchor_transfer/cohort.py","EXCLUDE"),
               pattern(EXP/"graph_memory_round3/real_swe/acquire.py","BAD"),
               pattern(EXP/"graph_memory_round64/trace_read/extract.py","EXTRA")]
    archive, hashes = {}, {}
    for model in MODELS:
        blob = (SOURCE/(model+"-index.xml")).read_bytes()
        hashes[model] = sha(blob)
        tree = ET.fromstring(blob)
        assert tree.find("{*}IsTruncated").text == "false"
        archive[model] = {}
        for record in tree.findall("{*}Contents"):
            key = record.find("{*}Key").text
            if key.endswith(".traj"):
                archive[model][Path(key).stem] = dict(key=key,size=int(record.find("{*}Size").text),
                    etag=record.find("{*}ETag").text.strip('"'))
    official = sha(PARQUET.read_bytes())
    original = json.loads((EXP/"graph_memory_round65/transfer/cohort.json").read_bytes())
    assert hashes == original["source_sha256"] and official == original["official_sha256"]
    assert sha(MAPPING.read_bytes()) == original["mapping_sha256"]
    by_repo = defaultdict(list)
    for r in pq.read_table(PARQUET,columns=["instance_id","repo","base_commit","problem_statement"]).to_pylist():
        issue,repo = r["instance_id"],r["repo"]
        if issue in old_ids or any(issue not in archive[m] for m in MODELS) or any(t.search(r["problem_statement"]) for t in filters):
            continue
        by_repo[repo].append((sha(("unseen67/v1/"+issue).encode()),issue,r["base_commit"]))
    eligible = {p:len(v) for p,v in sorted(by_repo.items())}
    capped = sorted((i,h,q,b,p) for p,items in by_repo.items() for i,(h,q,b) in enumerate(sorted(items)[:CAP]))
    tasks = {q:dict(repo=p,base=b,models={m:archive[m][q] for m in MODELS}) for _,_,q,b,p in capped[:MAXIMUM]}
    assert not old_ids.intersection(tasks)
    old_projects = set(x["repo"] for x in original["tasks"].values())
    return dict(tasks=tasks,cap_per_project=CAP,cap_total=MAXIMUM,eligible=eligible,
        project_counts=dict(Counter(x["repo"] for x in tasks.values())),unseen_projects=sorted(set(eligible)-old_projects),
        excluded_sizes={k:len(v) for k,v in old.items()},overlap={k:len(set(tasks)&v) for k,v in old.items()},
        archive_index_sha256=hashes,official_sha256=official,mapping_sha256=sha(MAPPING.read_bytes()),r3_selection_sha256=sha(OLD3.read_bytes()))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=select()
    blob=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"cohort.json"
    if args.verify:
        assert file.read_bytes()==blob
    else:
        file.write_bytes(blob)
    print(len(result["tasks"]),"distinct issues",result["project_counts"],result["overlap"],"eligible",sum(result["eligible"].values()),sha(blob))
