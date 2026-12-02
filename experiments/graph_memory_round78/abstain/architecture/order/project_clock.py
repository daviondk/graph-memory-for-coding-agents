"""Project commit times for allowed maintenance cases; join metadata with their exact base revision."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import urllib.request

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parents[1]))
from forecast import EXT, canonical, verified_rows, read_json
REV="d1704ac22bd5ba4e39e29dbf27744bf5bfc6008e"
URL=f"https://raw.githubusercontent.com/CodeAssureLabs/subsystem-agents-localization/{REV}/"


def get(url):
    req=urllib.request.Request(url,headers={"User-Agent":"graph-memory-public-artifact-metadata"})
    with urllib.request.urlopen(req,timeout=25) as res:
        return res.read()


def commit(x):
    key,repo,fix,base,day=x
    details={"id":key,"repo":repo,"fix":fix,"base":base,"day":day}
    try:
        raw=get(f"https://api.github.com/repos/{repo}/git/commits/{fix}")
    except OSError as err:
        return {**details,"timestamp":None,"metadata_error":str(err)}
    data=json.loads(raw)
    ts=data["committer"]["date"]
    assert data["sha"]==fix and data["parents"][0]["sha"]==base
    assert datetime.fromisoformat(ts).utcoffset().total_seconds()==0 and ts[:10]==day
    return {**details,"timestamp":ts,"metadata_sha256":sha256(raw).hexdigest()}


def calendar(verify):
    allowed=verified_rows(EXT,"inputs.jsonl.gz","prediction_manifest.json","inputs_sha256")
    keys={r["id"]:(r["repo"],r["base"]) for r in allowed}
    def check(info):
        assert len(info["rows"])==len(keys)==29
        assert {(r["id"],r["repo"],r["base"]) for r in info["rows"]}=={(k,*v) for k,v in keys.items()}
        for r in info["rows"]:
            assert r["fix"]==re.search(r"__[^-]+-([0-9a-f]{40})",r["id"]).group(1)
            assert not r["timestamp"] or r["timestamp"][:10]==r["day"]
    if verify:
        check(read_json(ROOT/"calendar.json"))
        return
    m=get(URL+"baselines/scripts/data_105.jsonl")
    b=get(URL+"data/benchmark.json")
    assert sha256(m).hexdigest()==read_json(EXT/"source_manifest.json")["metadata_sha256"]
    assert sha256(b).hexdigest()==read_json(EXT/"label_manifest.json")["release_file_sha256"]
    # Project only dates/identifiers from these tables.
    dates={r["instance_id"]:r["created_at"] for r in map(json.loads,m.splitlines()) if r["instance_id"] in keys}
    dates2={k:r["date"] for w in json.loads(b).values() for k,r in w.items() if k in keys}
    assert set(dates)==set(keys) and dates==dates2
    requests=[(k,repo,re.search(r"__[^-]+-([0-9a-f]{40})",k).group(1),base,dates[k]) for k,(repo,base) in sorted(keys.items())]
    with ThreadPoolExecutor(4) as pool:
        rows=list(pool.map(commit,requests))
    info={"revision":REV,"metadata_sha256":sha256(m).hexdigest(),"benchmark_sha256":sha256(b).hexdigest(),"rows":rows}
    check(info)
    (ROOT/"calendar.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
    print("Verified",sum(bool(r["timestamp"]) for r in rows),"exact commit times;",len(set(dates.values())),"distinct days.")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    calendar(p.parse_args().verify)
