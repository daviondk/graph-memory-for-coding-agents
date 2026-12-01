"""Stream canonical v2 corpora. Retain token counts only for the already sealed 20 addresses per query."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import tarfile
from urllib.request import urlopen
from rank_codenib import BASE, HERE, read, write

PIN="5901e1ee3aff048290db72edf9c63bc498b79ea3"
SOURCES={
    "code2test":"387cdfb25835b176ba27707d43dc31cae6b31514231923af237ad04deef19c0b",
    "comment2context":"be68161844d63c64e687e0c6da1d52434160fafcaf8932a5767fbe64b643b3f5",
    "trace2code":"19b252e8cfff42107fedc74005dbb6972f2970af33651ce0c1571546819e41c4",
    "edit2ripple":"a174196d69b531d176a65c76fea928b3f1c893710baa4efccc48e901ff404b2c",
}
LOCAL_EDIT=Path("D:/CodexResearch/x20-r54-code-links/agent_retrieval_bench_v2_edit2ripple.tar.zst")
TOKEN=re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[^A-Za-z0-9_\s]",re.UNICODE)


class CheckedStream:
    def __init__(self,source):
        self.source=source
        self.sha=hashlib.sha256()
        self.n=0

    def read(self, size):
        block=self.source.read(size)
        self.sha.update(block)
        self.n+=len(block)
        return block


def costs(kind, local=None):
    rows=read(HERE/"inputs.json.gz")
    needed=defaultdict(set)
    owners={}
    for r in rows.values():
        needed[r["base"]].update(r["paths"])
        assert owners.setdefault(r["base"],r["repo"])==r["repo"]
    counts=defaultdict(dict)
    seen=set()
    valid=set()
    rel="v2_"+kind
    url=f"https://huggingface.co/datasets/eyuansu71/agent_retrieval_bench/resolve/{PIN}/releases/{rel}/agent_retrieval_bench_{rel}.tar.zst"
    inp=local.open("rb") if local and local.exists() else urlopen(url,timeout=180)
    with inp:
        stream=CheckedStream(inp)
        with tarfile.open(fileobj=stream,mode="r|zst",bufsize=512*1024) as archive:
            for member in archive:
                if member.name.endswith("/corpus_manifest.jsonl"):
                    for entry in map(json.loads,archive.extractfile(member)):
                        if (not entry.get("status") or entry["status"]=="ok") and entry["base_commit"] in owners:
                            assert entry["repo"]==owners[entry["base_commit"]]
                            valid.add(entry["base_commit"])
                    continue
                if not member.name.endswith(".chunks.jsonl") or "/corpus/" not in "/"+member.name:
                    continue
                base=Path(member.name).name.split(".")[0]
                if base not in needed:
                    continue
                assert base not in seen
                seen.add(base)
                for line in archive.extractfile(member):
                    # ARB serializes the "kind" field of every chunk before its text.
                    pos=line.find(b'"kind"')
                    assert pos>=0
                    if not re.match(rb'"kind"\s*:\s*"file"',line[pos:pos+35]):
                        continue
                    chunk=json.loads(line)
                    assert chunk["kind"]=="file" and chunk["base_commit"]==base and chunk["repo"]==owners[base]
                    p=chunk["path"]
                    if p in needed[base]:
                        body=chunk.get("text") or ""
                        counts[base][p]=[len(TOKEN.findall("### "+p+"\n")),len(TOKEN.findall(body)),int(bool(body))]
        while stream.read(1024*1024):
            pass
    assert stream.sha.hexdigest()==SOURCES[kind] and seen==valid and {r["base"] for r in rows.values() if r["kind"]==kind} <= valid
    projection={q:[counts[r["base"]].get(p) for p in r["paths"]] for q,r in rows.items() if r["base"] in valid}
    return dict(kind=kind,archive_sha256=stream.sha.hexdigest(),compressed_bytes=stream.n,
                snapshots=len(seen),candidate_lookups=sum(len(needed[b]) for b in valid),costs=projection)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("task", choices=sorted(SOURCES))
    cli.add_argument("--archive",type=Path)
    cli.add_argument("--cache",type=Path,default=BASE)
    args=cli.parse_args()
    args.cache.mkdir(parents=True,exist_ok=True)
    data=costs(args.task,args.archive or (LOCAL_EDIT if args.task=="edit2ripple" else None))
    write(args.cache/("costs-"+args.task+".json.gz"),data)
    print(args.task,data["snapshots"],len(data["costs"]),data["compressed_bytes"],flush=True)
