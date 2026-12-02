"""Download nine released ranking files and archive only the allowlisted file-order projection."""
import gzip
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import sys
import urllib.request

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
from forecast import EXT, canonical, verified_rows

REV="d1704ac22bd5ba4e39e29dbf27744bf5bfc6008e"
METHODS=("agentless","cosil","rrl")
PREFIX=f"https://raw.githubusercontent.com/CodeAssureLabs/subsystem-agents-localization/{REV}/"


def project(spec):
    method,run,allow=spec
    path=f"baselines/results/{method}/run{run}/loc_outputs.jsonl"
    with urllib.request.urlopen(PREFIX+path,timeout=45) as response:
        body=response.read()
    rows={}
    for line in body.splitlines():
        # Parse but do not store other fields or any unselected task.
        data=json.loads(line)
        key=data["instance_id"]
        if key not in allow:
            continue
        assert key not in rows
        files=list(dict.fromkeys(data["found_files"]))
        assert all(isinstance(f,str) and f and not PurePosixPath(f).is_absolute() and ".." not in PurePosixPath(f).parts for f in files)
        rows[key]={"method":method,"id":key,"run":run,"repo":allow[key],"seq":key,"files":files}
    assert set(rows)==set(allow), (method,run,len(rows))
    return list(rows.values()), {"path":path,"bytes":len(body),"sha256":sha256(body).hexdigest(),
                                "projected":len(rows),"nonempty":sum(bool(r["files"]) for r in rows.values())}


def main():
    loc=verified_rows(EXT,"inputs.jsonl.gz","prediction_manifest.json","inputs_sha256")
    allow={r["id"]:r["repo"] for r in loc}
    assert len(allow)==29
    specs=[(name,run,allow) for name in METHODS for run in (1,2,3)]
    with ThreadPoolExecutor(3) as pool:
        parts=list(pool.map(project,specs))
    out=[r for rows,_ in parts for r in rows]
    out.sort(key=lambda r:(r["method"],r["id"],r["run"]))
    raw=canonical(out)
    info={"revision":REV,"artifacts":[meta for _,meta in parts],"rows":len(out),"projected_tasks":len(allow),
          "ranking_jsonl_sha256":sha256(raw).hexdigest()}
    (ROOT/"rankings.jsonl.gz").write_bytes(gzip.compress(raw,mtime=0))
    (ROOT/"sources.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
    print("Projected",len(out),"released task-runs across",len(parts),"files.")


if __name__=="__main__":
    main()
