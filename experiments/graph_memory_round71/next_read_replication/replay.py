"""Re-use run-3 identity, parsing and validation literally on known eligible run-4 tasks."""
from collections import Counter
import gzip
import importlib.util
import json
from pathlib import Path
import sys

import requests

HERE=Path(__file__).resolve().parent
R3=HERE.parent/"next_read_external"
sys.path.insert(0,str(R3))
from prepare import RUN2,RUN3,extract,record
checker_spec=importlib.util.spec_from_file_location("run3_interval_checker",R3/"check.py")
checker=importlib.util.module_from_spec(checker_spec)
checker_spec.loader.exec_module(checker)

RUN4=(4095923,"932ed5542618ababc488f55487739e6d72aacfbdd8b8fd30f11ebbfd84fd1932")


def load(p):
    p=Path(p)
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def save(name,value,verify):
    p=HERE/name
    data=(json.dumps(value,separators=(",",":"),sort_keys=True)+"\n").encode()
    if verify:
        assert data==(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes()),name
    else:
        p.write_bytes(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)


def main(verify):
    prior=load(R3/"episodes.json.gz")
    prior_receipt=load(R3/"source.json")
    assert extract.digest((R3/"prepare.py").read_bytes())==prior_receipt["files"]["prepare.py"]
    extract.OBJECTS=[*extract.OBJECTS[:2],RUN2,RUN3,RUN4]
    with requests.Session() as session:
        rows=extract.fetch(session,4)
    assert len(rows)==111
    episodes,ledger={},{}
    counters=Counter()
    audit=Counter()
    for raw in rows:
        row=json.loads(raw)
        sid=extract.anon("trace",row["trajectory_id"])
        receipt,_=extract.project(row,4)
        unit={k:receipt[k] for k in ("task","project","status")}
        ledger[sid]=unit
        if receipt["status"]=="included":
            episodes[sid],counts=record(row,sid,unit)
            unit["counts"]=counts
            counters.update(counts)
            checker.inspect(row,sid,episodes[sid],audit)
    assert len(ledger)==len(rows)
    calibration=extract.anon("task","ArcadeData__arcadedb-4281")
    assert [r["task"] for r in ledger.values() if r["status"]=="calibration"]==[calibration]
    intersection={}
    for dim in ("task","project"):
        a={r[dim] for r in episodes.values()}
        b={r[dim] for r in prior.values()}
        intersection[dim]=dict(run4=len(a),run3=len(b),intersection=len(a&b))
        if dim=="task":
            assert calibration not in a|b
    intersection["session"]=dict(run4=len(episodes),run3=len(prior),intersection=len(episodes.keys()&prior.keys()))
    assert intersection["session"]["intersection"]==0
    save("episodes.json.gz",episodes,verify)
    save("roster.json.gz",ledger,verify)
    source_files={f:extract.digest((HERE/f).read_bytes()) for f in ("episodes.json.gz","roster.json.gz","replay.py")}
    save("source.json",dict(files=source_files,source=extract.REV,archive=RUN4,included=len(episodes),counts=dict(counters),
                            shared_run3_implementation=prior_receipt["files"]["prepare.py"]),verify)
    save("audit.json",dict(coverage=dict(audit),overlap=intersection,calibration_excluded_both=True,
                           shared_run3_check=extract.digest((R3/"check.py").read_bytes())),verify)
    print(dict(counters),intersection,dict(audit))


if __name__=="__main__":
    main("--verify" in sys.argv)
