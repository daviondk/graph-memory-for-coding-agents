"""Extract only past Git events and the authors' top-20 lists, without using relevance labels."""
import argparse
from collections import defaultdict
import gzip
from hashlib import sha256, file_digest
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
R54 = EXP / "graph_memory_round54" / "code_links"
R55 = EXP / "graph_memory_round55" / "benchmark_history"
BENCH = Path("D:/CodexResearch/x20-r54-code-links/agent_retrieval_bench_v2_edit2ripple.tar.zst")
GIT = Path("D:/CodexResearch/x20-r55-edit-history")
RETRIEVERS = ("lexical", "repomap", "bm25")
PROTO = "0ce6af4ad218d37a3d68aacd9618ae12dee1007e0fca63c9dfd3e045a31d13bc"


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def write(path, obj):
    data = (json.dumps(obj,sort_keys=True, separators=(",",":") if path.suffix==".gz" else None,
                       indent=None if path.suffix==".gz" else 2)+"\n").encode()
    path.write_bytes(gzip.compress(data,mtime=0) if path.suffix==".gz" else data)


def digest(path):
    with path.open("rb") as f:
        return file_digest(f,"sha256").hexdigest()


def author_rows(archive, getter):
    info=read(R54/"source.json")
    assert digest(archive)==info["archive"]
    methods={}
    with tarfile.open(archive, "r|zst") as tar:
        for member in tar:
            for name in RETRIEVERS:
                if member.name==f"./eval/v2_edit2ripple/{name}_details.jsonl":
                    records=(json.loads(line) for line in tar.extractfile(member))
                    records={r["sample_id"]:getter(r) for r in records}
                    assert len(records)==58
                    methods[name]=records
    assert set(methods)==set(RETRIEVERS)
    return methods


def published_inputs(r):
    assert r["candidate_filter"]=="all_files" and r["task_type"]=="edit2ripple"
    paths=r["top_files"]
    assert len(set(paths))==len(paths)==20
    return r["repo"], r["base_commit"], paths


def history(record, git_dir):
    base=record["base"]
    keys=[row[0] for row in record["history"]]+[record["boundary"]]
    assert len(keys)==65 and keys[0]==base
    def git(args, data):
        return subprocess.check_output(["git","-C",str(git_dir),*args],input=data)
    raw=BytesIO(git(["cat-file","--batch"],("\n".join(keys[:-1])+"\n").encode()))
    edges=[]
    for a,b in zip(keys,keys[1:]):
        name,kind,length=raw.readline().split()
        body=raw.read(int(length))
        assert raw.read(1)==b"\n" and name.decode()==a and kind==b"commit"
        headers=body.split(b"\n\n",1)[0].splitlines()
        assert next(h.split()[1] for h in headers if h.startswith(b"parent ")).decode()==b
        edges.append(f"{a} {b}\n")
    diff=git(["diff-tree","--stdin","-r","--always","--no-renames","-m",
              "--diff-filter=AMT","--name-only","-z"],"".join(edges).encode())
    observed={}
    markers=set(keys[:-1])
    for part in diff.rstrip(b"\0").split(b"\0"):
        token=part.decode("utf-8","surrogateescape")
        if token in markers:
            assert token not in observed
            current=token
            observed[current]=[]
        else:
            observed[current].append(token)
    result=[]
    for rev,m,known_paths in record["history"]:
        changes=sorted(observed[rev])
        assert len(set(changes))==len(changes)==m
        if 2<=m<=20:
            assert changes==known_paths
        result.append((rev,m,set(changes)))
    return result


def build(archive, git_root):
    prior=read(R54/"forecasts.json.gz")
    info=read(R54/"source.json")
    assert digest(HERE/"PROTOCOL_RU.md")==PROTO
    base_rows=author_rows(archive,published_inputs)
    histories=read(R55/"history.json.gz")
    history_by_base={base:history(v,git_root/v["repo"].replace("/","__")) for base,v in histories.items()}
    tasks={}
    for q,(repo,base,_) in sorted(base_rows["lexical"].items()):
        paths={}
        for m,rows in base_rows.items():
            repo2,b2,order=rows[q]
            assert (repo,base)==(repo2,b2)
            paths[m]=order
        if q not in prior:
            assert q in info["excluded"]
            tasks[q]=dict(repo=repo,base=base,disabled=info["excluded"][q])
            continue
        row=prior[q]
        assert row["published_raw"]==paths and (repo,base)==(row["repo"], row["commit"])
        anchor=row["anchor"]
        candidates=set(p for batch in paths.values() for p in batch)-{anchor}
        events=[]
        for sha,m,files in history_by_base[base]:
            if 1<=m<=64 and anchor in files:
                events.append([sha,m,sorted(files & candidates)])
                if len(events)==8:
                    break
        tasks[q]=dict(repo=repo,base=base,anchor=anchor,published=paths,events=events)
    assert len(tasks)==58 and len(prior)==54
    return dict(protocol=PROTO,archive_sha=info["archive"],previous_history_sha=digest(R55/"history.json.gz"),
                previous_task_sha=digest(R54/"forecasts.json.gz"),tasks=tasks)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path,default=BENCH)
    p.add_argument("--git-root",type=Path,default=GIT)
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    output=HERE/"inputs.json.gz"
    result=build(args.archive,args.git_root)
    if args.verify:
        assert read(output)==result
    else:
        write(output,result)
    print("Validated 42 first-parent prefixes; projected inputs for",len(result["tasks"]),"official tasks.")
