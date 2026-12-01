"""Additional live TCP controls on two non-overlapping external panels."""
from argparse import ArgumentParser
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"point_refill"))
from run_points import study, play as play_point, Partial, write, load, R61
from run_cache import play as full_play

PROTO="cb1d40aa56986498ec584f6002e2cca62b59e783bdad318fdc9f292a135c9f7b"

def run(job):
    panel,repo,stream=job
    cases=study(job,methods=("threats","frontier"),reader_class=Partial,scratch=HERE,widths=(16,32))
    with TemporaryDirectory(dir=HERE) as tmp:
        path=Path(tmp)/"source.sqlite"
        for cap,method in ((0,"stateless"),(1024,"full_map"),(4096,"full_map")):
            key=f"{panel}/{cap}/0/{method}/{repo}"
            output=full_play(path,stream,cap,method,None)
            rows=[]
            for row in output["records"]:
                r=[row["prefix"],row["anchor"],row["reason"],row["req"],row["reply"],row["resident"]]
                if row["req"]:
                    r.append(row["sql"])
                rows.append(r)
            cases[key]=dict(rows=rows,rank_sha=output["rank_sha"],peak=output["peak"],tx_sha=output["tx_sha"],rx_sha=output["rx_sha"])
            path.unlink()
    return cases


def summarize(raw):
    from run_points import aggregate
    for key,case in raw["cases"].items():
        panel,cap,width,mode,repo=key.split("/",4)
        assert case["rank_sha"]==raw["cases"][f"{panel}/0/0/stateless/{repo}"]["rank_sha"]
    return aggregate(raw)


def main():
    parser=ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    assert sha256((HERE/"PROTOCOL.md").read_bytes().replace(b"\r\n",b"\n")).hexdigest()==PROTO
    src={p:HERE.parent/d/"events.json.gz" for p,d in (("new","panel"),("confirmation","confirmation"))}
    hashes={p:sha256(f.read_bytes()).hexdigest() for p,f in src.items()}
    fp=HERE/"frames.json.gz"
    stats=HERE/"results.json"
    if args.verify:
        raw=load(fp)
        assert raw["sources"]==hashes and raw["protocol"]==PROTO and len(raw["cases"])==132
        assert summarize(raw)==load(stats)
        print("verified 132 physical replays and their exact rank hashes")
        return
    jobs=[(g,r,events) for g,p in src.items() for r,events in load(p).items()]
    raw=dict(sources=hashes,protocol=PROTO,cases={})
    with ProcessPoolExecutor(max_workers=3) as pool:
        for obj in pool.map(run,jobs):
            raw["cases"].update(obj)
    write(fp,raw)
    write(stats,summarize(raw))
    print("completed",len(raw["cases"]),"physical replays")

if __name__=="__main__":
    main()
