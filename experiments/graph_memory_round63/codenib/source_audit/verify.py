"""Independent primary-source linkage of ARB v1 vs all positive v2 releases for CodeNib."""
import argparse
import ast
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import tarfile
from urllib.request import Request, urlopen

HERE=Path(__file__).resolve().parent
SCRATCH=Path("D:/CodexResearch")
PIN="5901e1ee3aff048290db72edf9c63bc498b79ea3"
EVAL="07014c986f3deadb1548c62b32c0ffbe6a81465d"
EVAL_URL=f"https://raw.githubusercontent.com/eyuansu62/agent-retrieval-bench/{EVAL}/src/agent_retrieval_bench/baseline.py"
EVAL_SHA="5a82f9a087eb90f9ada2ad6b6047fe8b9781b013749f3d176b1cbdbe7b7f05d1"
HF=f"https://huggingface.co/datasets/eyuansu71/agent_retrieval_bench/resolve/{PIN}/releases"
RELEASES=("agent_retrieval_bench","v2_code2test","v2_comment2context","v2_trace2code","v2_edit2ripple")


def canonical(obj):
    return json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()


def fetch(url,partial=False):
    headers={"User-Agent":"ARB-source-comparability/1"}
    if partial:
        headers["Range"]="bytes=0-4194303"
    return urlopen(Request(url,headers=headers),timeout=120)


def gold_function():
    with fetch(EVAL_URL) as handle:
        code=handle.read()
    assert sha256(code).hexdigest()==EVAL_SHA
    tree=ast.parse(code)
    members=[n for n in tree.body if
             isinstance(n,ast.ImportFrom) and n.module=="__future__" or
             isinstance(n,ast.FunctionDef) and n.name in {"target_gold_files","_dedupe","_gold_paths"}]
    assert len(members)==4
    env={}
    exec(compile(ast.Module(members,type_ignores=[]),EVAL_URL,"exec"),env)
    return env["target_gold_files"]


class Hashed:
    def __init__(self,source):
        self.source=source
        self.sha=sha256()
        self.total=0

    def read(self,n):
        b=self.source.read(n)
        self.sha.update(b)
        self.total+=len(b)
        return b


def raw_samples(release,source_dir,full):
    name=("agent_retrieval_bench" if release==RELEASES[0] else "agent_retrieval_bench_"+release)+".tar.zst"
    relative=f"{release}/{name}"
    base_url=f"{HF}/{relative}"
    with fetch(base_url+".sha256") as entry:
        expected=entry.read().split()[0].decode()
    local=source_dir / name if source_dir else None
    if local is None or not local.is_file():
        fallback={"agent_retrieval_bench":"x20-r54-trace-choice","v2_edit2ripple":"x20-r54-code-links"}
        local=SCRATCH/fallback[release]/name if release in fallback else None
    if local is not None and not local.exists():
        local=None
    handle=local.open("rb") if local is not None else fetch(base_url+("?download=1&mode=full" if full else "?download=1"),not full)
    with closing(handle):
        source=Hashed(handle)
        with tarfile.open(fileobj=source,mode="r|zst") as archive:
            for m in archive:
                if m.name.removeprefix("./")==f"benchmark/{release}/samples.jsonl":
                    samples=archive.extractfile(m).read()
                    assert len(samples)==m.size
                    break
            else:
                raise ValueError(f"{release}: missing samples member")
        if full:
            while source.read(1024*1024):
                pass
            assert source.sha.hexdigest()==expected,(release,source.total,source.sha.hexdigest(),expected)
    return samples,dict(archive=relative,official_archive_sha256=expected,samples_sha256=sha256(samples).hexdigest(),
                        sample_bytes=len(samples)),source.total


def project(row,gold):
    query=row["query"]
    kind=row["task_type"]
    if kind=="code2test":
        anchors=query.get("implementation_files",[query.get("changed_file")])
    elif kind=="comment2context":
        assert query["given_file"]==query["path"]
        anchors=[query["given_file"]]
    elif kind=="edit2ripple":
        anchors=[query["anchor_file"]]
    else:
        assert kind=="trace2code"
        anchors=[]
    assert all(isinstance(s,str) and s for s in anchors)
    return dict(repo=row["repo"],base=row["base_commit"],kind=kind,anchors=list(dict.fromkeys(anchors)),
                gold_files=sorted(gold(row)))


def scan(release,gold,source_dir,full):
    raw,log,size=raw_samples(release,source_dir,full)
    projected,query_hashes={},{}
    for r in map(json.loads,raw.splitlines()):
        q=r["id"]
        assert q not in projected
        projected[q]=project(r,gold)
        query_hashes[q]=sha256(canonical(r["query"])).hexdigest()
    log.update(n=len(projected),query_digest=sha256(canonical(query_hashes)).hexdigest(),
               projection_digest=sha256(canonical(projected)).hexdigest())
    return release,(projected,query_hashes,log,size)


def compute(source_dir,full):
    gold=gold_function()
    with ThreadPoolExecutor(5) as pool:
        futures=[pool.submit(scan,r,gold,source_dir,full) for r in RELEASES]
        groups=dict(f.result() for f in futures)
    first,first_q,_,_=groups[RELEASES[0]]
    assert len(first)==287
    merged,all_q={},{}
    for release in RELEASES[1:]:
        data,queries,_,_=groups[release]
        assert not merged.keys() & data.keys()
        merged.update(data)
        all_q.update(queries)
    assert len(merged)==345 and set(first)<set(merged)
    assert {q for q,r in merged.items() if r["kind"]=="edit2ripple"}==merged.keys()-first.keys()
    checks=Counter()
    for q,r in first.items():
        v=merged[q]
        for field in ("repo","base","kind","anchors","gold_files"):
            checks[field]+=r[field]==v[field]
        checks["complete_query_object"]+=first_q[q]==all_q[q]
    counts=dict(Counter(r["kind"] for r in merged.values()))
    assert counts==dict(code2test=106,comment2context=80,trace2code=101,edit2ripple=58)
    report=dict(dataset_revision=PIN,evaluator_revision=EVAL,evaluator_module_sha256=EVAL_SHA,
                n_v1=len(first),n_v2=len(merged),same_ID_overlap=len(set(first)&set(merged)),v2_by_type=counts,
                identical_fields_on_287=dict(checks),
                v2_only=len(merged.keys()-first.keys()),release_members={key:groups[key][2] for key in RELEASES},
                differs={k:sorted(q for q,r in first.items() if (first_q[q]!=all_q[q] if k=="complete_query_object" else r[k]!=merged[q][k]))
                         for k in checks},
                query_object="canonical UTF-8 JSON with sorted object keys; array ordering unchanged",
                proof_boundary="Same base_commit and query/gold fields do not establish identical corpus chunking or ranking protocols.")
    return merged,report,{r:groups[r][3] for r in RELEASES}


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--source-dir",type=Path)
    cli.add_argument("--full",action="store_true",help="Stream each complete compressed release and validate its official SHA-256.")
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    data,report,amounts=compute(args.source_dir,args.full)
    output=HERE/"canonical.json.gz"
    packed=gzip.compress(canonical(data)+b"\n",mtime=0)
    report["canonical_gzip_sha256"]=sha256(packed).hexdigest()
    record=HERE/"audit.json"
    if args.verify:
        assert output.read_bytes()==packed and json.loads(record.read_bytes())==report
    else:
        output.write_bytes(packed)
        record.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    if args.full:
        full_record=HERE/"full-archive-audit.json"
        full_data=dict(complete_archive_bytes=amounts,all_publisher_digests_exact=True,
                       canonical_gzip_sha256=sha256(packed).hexdigest())
        if args.verify and full_record.exists():
            assert json.loads(full_record.read_bytes())==full_data
        else:
            full_record.write_text(json.dumps(full_data,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    print(report["v2_by_type"],report["identical_fields_on_287"],report["canonical_gzip_sha256"])
