"""Select disjoint issue IDs using pinned official metadata, without reading any new trace."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import urllib.parse
from urllib.request import urlopen
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"search_memory"))
from common import read, encode, digest

PROTO_SHA = "048728fb472104dc2aacfecb38738c332ff9c54ef45c32c48d49998ced0d5b09"
OFFICIAL = "https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified/resolve/c104f840cc67f8b6eec6f759ebc8b2693d585d4a/data/test-00000-of-00001.parquet"
DATA_SHA = "a45b1fe4e2f0c8390b2b2938ac83e92ed5979000856808f3679c07812e9e6dcd"
S3 = "https://swe-bench-submissions.s3.amazonaws.com/"
LIMIT = 2621440
EXCLUDE = re.compile(r"\b(?:CVE-\d+|vulnerabilit\w*|exploit\w*|attack\w*|malicious|bypass\w*|inject\w*|denial.of.service|XSS|CSRF|security|unsafe|untrusted|credential\w*|authenticat\w*|authoriz\w*|password\w*|encrypt\w*|cryptograph\w*|certificat\w*|SSL|TLS|privilege\w*|insecure|sandbox|remote.code|secret\w*|pickle\w*)\b", re.I)


def bind(cache, parquet):
    import pyarrow as pa
    import pyarrow.parquet as pq
    assert digest(HERE/"PROTOCOL_RU.md")==PROTO_SHA
    previous = read(EXP/"graph_memory_round16/anchor_transfer/cohort.json")
    r11 = set(read(EXP/"graph_memory_round11/readback/views.gz"))
    r57 = set(previous["tasks"])
    assert len(r11)==199 and len(r57)==54 and r11.isdisjoint(r57)
    data = parquet.read_bytes() if parquet else urlopen(OFFICIAL,timeout=60).read()
    assert sha256(data).hexdigest()==DATA_SHA
    indices = {}
    for model,ref in sorted(previous["archives"].items()):
        path = cache / (model + "-index.xml") if cache else None
        raw = path.read_bytes() if path and path.is_file() else urlopen(ref["uri"],timeout=45).read()
        assert sha256(raw).hexdigest()==ref["sha256"]
        xml = ET.fromstring(raw)
        assert xml.find("{*}IsTruncated").text=="false"
        tuples = {}
        for node in xml.findall("{*}Contents"):
            key = node.find("{*}Key").text
            etag = node.find("{*}ETag").text.strip('"')
            size = int(node.find("{*}Size").text)
            if key.endswith(".traj") and 0<size<=LIMIT and re.fullmatch("[0-9a-f]{32}",etag):
                tuples[Path(key).stem] = dict(key=key,etag=etag,bytes=size)
        indices[model] = tuples
    buckets = defaultdict(list)
    metadata = pq.read_table(pa.BufferReader(data),columns=["repo","instance_id","problem_statement"]).to_pylist()
    for r in metadata:
        i = r["instance_id"]
        if i not in (r11 | r57) and not EXCLUDE.search(r["problem_statement"]) and all(i in m for m in indices.values()):
            buckets[r["repo"]].append(i)
    tasks = {}
    for repo,options in sorted(buckets.items()):
        selected = sorted(options, key=lambda i: sha256(("r61-independent-search/" + i).encode()).hexdigest())
        for i in selected[:24 if repo=="django/django" else 8]:
            tasks[i]=dict(repo=repo,traces={m:idx[i] for m,idx in indices.items()})
    return dict(tasks=tasks,archive_origin=S3,index_pins=previous["archives"],dataset=OFFICIAL,dataset_sha256=DATA_SHA,
                exclude_r11=len(r11),exclude_r57=len(r57),eligible={k:len(v) for k,v in sorted(buckets.items())},
                protocol_sha256=PROTO_SHA,declared_download_bytes=sum(t["bytes"] for c in tasks.values() for t in c["traces"].values()))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--index-dir",type=Path)
    ap.add_argument("--parquet",type=Path)
    ap.add_argument("--verify",action="store_true")
    args=ap.parse_args()
    cohort=bind(args.index_dir,args.parquet)
    if args.verify:
        assert cohort==read(HERE/"cohort.json")
    else:
        (HERE/"cohort.json").write_bytes(encode("cohort.json",cohort))
    print(len(cohort["tasks"]),cohort["eligible"],cohort["declared_download_bytes"],digest(HERE/"cohort.json"))
