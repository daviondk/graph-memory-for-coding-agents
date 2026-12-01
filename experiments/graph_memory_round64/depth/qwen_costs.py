"""Extract only author-corpus token lengths for original native Qwen8 top-20 paths."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import tarfile
from rank_depth import HERE, R63, read, write

ARCHIVE=Path("D:/CodexResearch/x20-r54-trace-choice/agent_retrieval_bench.tar.zst")
EXPECTED="17389762ef87795de1a5d604fc1c9a26942b3e635b3c4ce4a0f59f8d456b555b"
TOKEN=re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[^A-Za-z0-9_\s]",re.UNICODE)


def build(archive):
    with archive.open("rb") as f:
        assert hashlib.file_digest(f,"sha256").hexdigest()==EXPECTED
    tasks=read(R63/"dense_transfer"/"inputs.json.gz")
    needed=defaultdict(set)
    owners={}
    for task in tasks.values():
        needed[task["base"]].update(task["paths"])
        assert owners.setdefault(task["base"],task["repo"])==task["repo"]
    counts=defaultdict(dict)
    seen=set()
    with tarfile.open(archive,"r|zst",bufsize=512*1024) as tar:
        for member in tar:
            if not member.name.endswith(".chunks.jsonl") or "/corpus/" not in "/"+member.name:
                continue
            base=Path(member.name).name.split(".")[0]
            if base not in needed:
                continue
            assert base not in seen;seen.add(base)
            for line in tar.extractfile(member):
                pos=line.find(b'"kind"')
                assert pos>=0
                if not re.match(rb'"kind"\s*:\s*"file"',line[pos:pos+35]):
                    continue
                chunk=json.loads(line)
                assert chunk["kind"]=="file" and chunk["repo"]==owners[base] and chunk["base_commit"]==base
                path=chunk["path"]
                if path in needed[base]:
                    body=chunk.get("text") or ""
                    counts[base][path]=[len(TOKEN.findall("### "+path+"\n")),len(TOKEN.findall(body)),int(bool(body))]
    assert seen==set(needed)
    occurrence={q:[counts[t["base"]].get(p) for p in t["paths"]] for q,t in tasks.items()}
    return dict(archive_sha256=EXPECTED,bases=len(seen),lookups=sum(len(v) for v in needed.values()),costs=occurrence,
                missing=sum(c is None for v in occurrence.values() for c in v))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--archive",type=Path,default=ARCHIVE)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    res=build(args.archive)
    if args.verify:
        assert res==read(HERE/"qwen8-costs.json.gz")
    else:
        write(HERE/"qwen8-costs.json.gz",res)
    print(res["bases"],res["lookups"],res["missing"])
