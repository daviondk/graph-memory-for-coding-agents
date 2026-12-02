"""Fetch only the index and selected trajectories from the immutable Nebius Parquet."""
import argparse
import collections
import concurrent.futures
import gzip
import hashlib
import io
import json
import re
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq

REVISION = "35455389ab51bf5e2306bfd436ef72d0f98bf882"
DATASET = "nebius/SWE-rebench-openhands-trajectories"
URL = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/trajectories.parquet"
SIZE = 2079503354


def fetch(url, byte_range=None):
    for attempt in range(4):
        try:
            headers = {"User-Agent": "BrainBox-reproduction/1.0", "Accept-Encoding": "identity"}
            if byte_range:
                a, b = byte_range
                headers["Range"] = f"bytes={a}-{b}"
                url_part = f"{url}?range={a}-{b}"
            else:
                url_part = url
            with urllib.request.urlopen(urllib.request.Request(url_part, headers=headers), timeout=80) as r:
                if byte_range and (r.status != 206 or r.headers["Content-Range"] != f"bytes {a}-{b}/{SIZE}"):
                    raise ValueError(f"Incorrect Content-Range: {r.headers['Content-Range']}")
                data = r.read()
                if byte_range and len(data) != b-a+1:
                    raise ValueError("Incomplete byte range")
                return data
        except (OSError, ValueError):
            if attempt == 3:
                raise
            time.sleep(2**attempt)


class Remote(io.RawIOBase):
    def __init__(self):
        self.pos = 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def seek(self, offset, whence=0):
        self.pos = offset if whence == 0 else (SIZE if whence == 2 else self.pos) + offset
        return self.pos

    def tell(self):
        return self.pos

    def read(self, length=-1):
        end = SIZE if length < 0 else min(SIZE, self.pos+length)
        if end <= self.pos:
            return b""
        data = fetch(URL, (self.pos, end-1))
        self.pos = end
        return data


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("--metadata", action="store_true")
    parser.add_argument("--data", action="store_true")
    args = parser.parse_args()
    args.scratch.mkdir(parents=True, exist_ok=True)
    metadata_path = args.scratch/"roster.json"
    if args.metadata:
        file = pq.ParquetFile(Remote())
        print(file.num_row_groups, file.metadata.num_rows, file.schema.names, flush=True)
        def group(i):
            rows = pq.ParquetFile(Remote(), metadata=file.metadata).read_row_group(i, columns=["repo", "instance_id", "resolved"],use_threads=False).to_pylist()
            return rows
        all_rows = []
        with concurrent.futures.ThreadPoolExecutor(12) as pool:
            for i, rows in enumerate(pool.map(group,range(file.num_row_groups))):
                all_rows.extend((i, j, x) for j,x in enumerate(rows))
        projects = collections.defaultdict(dict)
        for offset, (g, inside, row) in enumerate(all_rows):
            repo, issue = row["repo"], row["instance_id"]
            order = re.search(r"-(\d+)$",issue)
            projects[repo].setdefault(issue, {"repo":repo,"instance":issue,"offset":offset,"group":g,"within":inside,"order":int(order[1]) if order else 0,"resolved":row["resolved"]})
        counts = sorted(((repo,len(tasks)) for repo,tasks in projects.items()),key=lambda x:(-x[1],x[0]))
        sorter = "let x=JSON.parse(require('fs').readFileSync(0,'utf8'));x.sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));console.log(JSON.stringify(x))"
        counts = json.loads(subprocess.run(["node", "-e", sorter], input=json.dumps(counts), text=True, capture_output=True, check=True).stdout)
        selected = [task for i in [1,3] for task in sorted(projects[counts[i][0]].values(), key=lambda t:(t["order"],t["offset"]))[:20]]
        write_json(metadata_path, {"revision":REVISION,"rows":len(all_rows),"groups":file.num_row_groups,"counts":counts,"selected":selected})
        print("selected",[(r["repo"],r["offset"]) for r in selected],flush=True)
    if args.data:
        roster = json.loads(metadata_path.read_text(encoding="utf-8"))["selected"]
        def one(task):
            offset = task["offset"]
            out = args.scratch / f"private-{offset}.json.gz"
            if out.exists():
                return
            url = "https://datasets-server.huggingface.co/rows?"+urllib.parse.urlencode({"dataset":DATASET,"config":"default","split":"train","offset":offset,"length":1})
            try:
                payload = json.loads(fetch(url))["rows"][0]
                row = payload["row"]
                if "trajectory" in payload["truncated_cells"] or (row["repo"],row["instance_id"])!=(task["repo"],task["instance"]):
                    raise ValueError("row truncated or identity differs")
                # Independent pinned Parquet still supplies the selection; full column fallback below.
                with gzip.open(out,"wt",encoding="utf-8") as f:
                    json.dump(row,f,separators=(",",":"))
                print("acquired viewer",offset,flush=True)
            except Exception as exc:
                print("viewer fallback",offset,type(exc).__name__,flush=True)
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            list(pool.map(one,roster))
        needs = collections.defaultdict(list)
        for task in roster:
            if not (args.scratch/f"private-{task['offset']}.json.gz").exists():
                needs[task["group"]].append(task)
        if needs:
            file = pq.ParquetFile(Remote())
            for group_num,tasks in sorted(needs.items()):
                batch = file.read_row_group(group_num,columns=["repo","instance_id","trajectory","trajectory_id","resolved"], use_threads=False)
                for task in tasks:
                    row = batch.slice(task["within"],1).to_pylist()[0]
                    if (row["repo"],row["instance_id"])!=(task["repo"],task["instance"]):
                        raise ValueError("pinned Parquet identity mismatch")
                    with gzip.open(args.scratch/f"private-{task['offset']}.json.gz","wt",encoding="utf-8") as f:
                        json.dump(row,f,separators=(",",":"))
                    print("acquired parquet",task["offset"],flush=True)
                del batch

if __name__ == "__main__":
    main()
