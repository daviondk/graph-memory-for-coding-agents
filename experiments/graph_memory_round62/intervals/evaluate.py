"""Paired physical replays and per-repository comparisons for lower bounds and ID birth."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
from interval_client import ARMS, IntervalClient
from run_points import PANELS, EXP, aggregate, load, study, write

HERE=Path(__file__).resolve().parent
PROTO="3ccfd0a8d75135377eef7733c9f21b14f97fe8f227107a1e8fbb97acab28a76b"


def run(job):
    return study(job,methods=ARMS,reader_class=IntervalClient,scratch=HERE)


def summary(raw):
    results=aggregate(raw)
    for key,case in raw["cases"].items():
        panel,cap,width,mode,repo=key.split("/",4)
        group=results[f"{panel}/{cap}/{width}/{mode}"]
        work=case["client_work"]
        for n in ("known_at_birth","excluded_by_lower_bound"):
            group["projects"][repo][n]=work.get(n,0)
            group["total"][n]+=work.get(n,0)
    return results


def main():
    parser=ArgumentParser()
    parser.add_argument("--confirmation",action="store_true")
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--workers",type=int,default=3)
    args=parser.parse_args()
    assert sha256((HERE/"PROTOCOL.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTO
    base=HERE.parent
    if args.confirmation:
        panels={"confirmation":base/"confirmation/events.json.gz"}
        control=load(base/"point_refill/confirm-frames.json.gz")["cases"]
        stem="confirm"
    else:
        panels={g:EXP/d/"events.json.gz" for g,d in PANELS.items()}|{"new":base/"panel/events.json.gz"}
        control=load(base/"point_refill/frames.json.gz")["cases"]|load(base/"point_refill/new-frames.json.gz")["cases"]
        stem="development"
    hashes={g:sha256(p.read_bytes()).hexdigest() for g,p in panels.items()}
    fp=HERE/(stem+"-frames.json.gz")
    stats=HERE/(stem+"-results.json")
    jobs=[(g,r,events) for g,p in panels.items() for r,events in load(p).items()]
    if args.verify:
        raw=load(fp)
    else:
        raw=dict(protocol=PROTO,sources=hashes,cases={})
        with ProcessPoolExecutor(max_workers=args.workers) as workers:
            for cases in workers.map(run,jobs):
                raw["cases"].update(cases)
    assert raw["protocol"]==PROTO and raw["sources"]==hashes and len(raw["cases"])==len(jobs)*20
    checked=0
    for key,v in raw["cases"].items():
        panel,cap,width,method,repo=key.split("/",4)
        b=f"{panel}/{cap}/{width}/threats/{repo}"
        assert v["rank_sha"]==raw["cases"][b]["rank_sha"]
        if method=="threats" and control:
            ref=control[key]
            assert all(ref[n]==v[n] for n in ("rows","rank_sha","peak","tx_sha","rx_sha"))
            checked+=len(ref["rows"])
    if args.verify:
        assert summary(raw)==load(stats)
    else:
        write(fp,raw)
        write(stats,summary(raw))
    print(len(raw["cases"]),"physical replays;",checked,"preceding baseline positions matched")
if __name__=="__main__":
    main()
