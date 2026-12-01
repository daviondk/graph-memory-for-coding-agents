"""Independently enumerate measured prefixes and the sizes of observed change sets."""
from argparse import ArgumentParser
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent


def summarize(rows):
    eligible=sum(2<=len(names)<=64 for _,names in rows)
    preceding=0
    sizes=Counter()
    measured=[]
    for step,(sha,names) in enumerate(rows):
        n=len(names)
        if n<2 or n>64:
            continue
        if n==2:
            bucket="2"
        elif n<=4:
            bucket="3-4"
        elif n<=8:
            bucket="5-8"
        elif n<=16:
            bucket="9-16"
        else:
            bucket="17-64"
        sizes[bucket]+=1
        if step>=64 and preceding>=eligible//2:
            anchor=names[int(sha,16)%n]
            measured.append([step,sha,anchor,preceding])
        preceding+=1
    code=json.dumps(measured,separators=(",",":"),ensure_ascii=True).encode()
    return dict(transitions=len(rows),eligible=eligible,eligible_sizes=dict(sizes),
                post_dense=len(measured),query_schedule_sha256=sha256(code).hexdigest())


def run():
    data=json.loads(gzip.decompress((HERE/"events.json.gz").read_bytes()))
    inventory=json.loads((HERE/"panel.json").read_bytes())
    summary={name:summarize(rows) for name,rows in data.items()}
    for name,evidence in summary.items():
        for key in ("transitions","eligible","post_dense"):
            assert evidence[key]==inventory["per_project"][name][key]
    sizes=Counter()
    for evidence in summary.values():
        sizes.update(evidence["eligible_sizes"])
    return dict(archive_sha256=sha256((HERE/"events.json.gz").read_bytes()).hexdigest(),
                per_project=summary,eligible_sizes=dict(sizes))


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    evidence=(json.dumps(run(),sort_keys=True,indent=2)+"\n").encode()
    path=HERE/"schedule.json"
    if args.verify:
        assert path.read_bytes()==evidence
    else:
        path.write_bytes(evidence)
    print(json.loads(evidence)["eligible_sizes"])
