"""Select independent paired SWE-agent trajectories using issue metadata and public object indexes."""
import argparse
import ast
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
MODELS = ("20240402_sweagent_gpt4","20240620_sweagent_claude3.5sonnet")


def digest(blob):
    return sha256(blob).hexdigest()


def pattern(path, name):
    node = next(n for n in ast.parse(path.read_bytes()).body if isinstance(n,ast.Assign) and getattr(n.targets[0],"id",None)==name)
    return re.compile(ast.literal_eval(node.value.args[0]), re.I)


def select(index_dir, parquet, mapping):
    import pyarrow.parquet as pq
    old = set(json.loads((EXP/"graph_memory_round16/anchor_transfer/cohort.json").read_bytes())["tasks"])
    known = {r["instance_id"] for r in csv.DictReader(mapping.read_text("utf-8-sig").splitlines())}
    assert len(old)==54 and len(known)==300
    indexes = {}
    files = {}
    for model in MODELS:
        blob = (index_dir/(model+"-index.xml")).read_bytes()
        files[model]=digest(blob)
        tree=ET.fromstring(blob)
        assert tree.find("{*}IsTruncated").text=="false"
        records=[(r.find("{*}Key").text,r.find("{*}ETag").text.strip('"'),int(r.find("{*}Size").text)) for r in tree.findall("{*}Contents")]
        indexes[model]={Path(k).stem:dict(key=k,etag=h,size=b) for k,h,b in records if k.endswith(".traj")}
    block=[pattern(EXP/"graph_memory_round16/anchor_transfer/cohort.py","EXCLUDE"),
           pattern(EXP/"graph_memory_round3/real_swe/acquire.py","BAD"),
           pattern(EXP/"graph_memory_round64/trace_read/extract.py","EXTRA")]
    groups={}
    elig=0
    for row in pq.read_table(parquet, columns=["instance_id","repo","problem_statement","base_commit"]).to_pylist():
        issue,repo=row["instance_id"],row["repo"]
        if issue in known or issue in old or not all(issue in v for v in indexes.values()):
            continue
        if any(pat.search(row["problem_statement"]) for pat in block):
            continue
        elig+=1
        groups.setdefault(repo,[]).append((issue,row["base_commit"]))
    tasks={}
    for repo, options in sorted(groups.items()):
        for issue,base in sorted(options,key=lambda o:digest(("transfer65/"+o[0]).encode()))[:5]:
            tasks[issue]=dict(repo=repo,base=base,models={m:indexes[m][issue] for m in MODELS})
    assert not tasks.keys() & (known|old)
    return dict(tasks=tasks,eligible=elig,overlap_read=0,overlap_swe61=0,source_sha256=files,
                official_sha256=digest(parquet.read_bytes()),mapping_sha256=digest(mapping.read_bytes()))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--indexes",type=Path,default=Path("D:/CodexResearch/x20-anchor-transfer"))
    cli.add_argument("--parquet",type=Path,default=Path("D:/CodexResearch/x20-bench-workspace/work/graph_memory_round3/real_swe/official_verified.parquet"))
    cli.add_argument("--mapping",type=Path,default=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context/evaluation_library.csv"))
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=select(args.indexes,args.parquet,args.mapping)
    name=HERE/"cohort.json"
    if args.verify:
        assert json.loads(name.read_bytes())==result
    else:
        name.write_bytes((json.dumps(result,sort_keys=True,indent=2)+"\n").encode())
    tasks=result["tasks"]
    print(len(tasks),"tasks",len({x["repo"] for x in tasks.values()}),"projects",sum(v["size"] for x in tasks.values() for v in x["models"].values()),"bytes")
