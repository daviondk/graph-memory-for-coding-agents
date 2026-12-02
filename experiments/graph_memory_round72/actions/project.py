"""Download fixed public objects in memory and serialize past-only policies before scoring."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import md5, sha256
import json
import sys
import time
from urllib.parse import quote
from model import HERE, read, save, forecast_one
from cohort import get, S3
from extract import extract


def project(row):
    for attempt in range(3):
        try:
            blob, head = get(S3+quote(row["key"]), row["bytes"], {"If-Match": '"'+row["etag"]+'"'})
            assert len(blob) == row["bytes"]
            assert (head.get("ETag", head.get("etag")) or "").strip('"') == row["etag"]
            if "-" not in row["etag"]:
                assert md5(blob).hexdigest() == row["etag"]
            nodes, labels, stats = extract(json.loads(blob))
            record = dict(id=row["id"], release=row["release"], repo=row["repo"], nodes=nodes,
                          stats=stats, raw_sha256=sha256(blob).hexdigest())
            return record, {str(k): v for k,v in labels.items()}, "ok"
        except OSError as err:
            if attempt == 2:
                return None, None, type(err).__name__ + " " + str(err)[:110]
            time.sleep(.5 * (attempt+1))
        except (ValueError, KeyError, TypeError) as err:
            return None, None, type(err).__name__ + " " + str(err)[:110]


def run(fetch, verify):
    roster = read(HERE / "roster.json.gz")
    if fetch:
        sources, labels, status = [], {}, {}
        with ThreadPoolExecutor(max_workers=5) as pool:
            for row, (src, gold, ok) in zip(roster, pool.map(project, roster)):
                status[row["id"]] = ok
                if ok == "ok":
                    sources.append(src)
                    labels[row["id"]] = gold
        save(HERE / "observations.json.gz", sources, verify)
        save(HERE / "closed-labels.json.gz", labels, verify)
        save(HERE / "access.json", status, verify)
    sources = read(HERE / "observations.json.gz")
    past = read(HERE / "closed-labels.json.gz")
    fits = read(HERE / "training.json")
    out = {r["id"]: forecast_one(r, past[r["id"]], fits) for r in sources}
    save(HERE / "predictions.json.gz", out, verify)
    names = ("PROTOCOL_RU.md", "model.py", "project.py", "roster.json.gz", "training.json", "observations.json.gz",
             "closed-labels.json.gz", "access.json", "predictions.json.gz")
    seal = {p: sha256((HERE/p).read_bytes()).hexdigest() for p in names}
    save(HERE / "seal.json", seal, verify)
    print("available", len(out), "of", len(roster), "node predictions", sum(map(len, out.values())))


if __name__ == "__main__":
    run("--fetch" in sys.argv, "--verify" in sys.argv)
