"""Rebuild the registered MiMo roster from metadata and verify individual blobs."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
import json
from pathlib import Path
import sys
import time
from urllib.request import urlopen

NAME = "choucsan/mimo-claude-code-traces-1k"
PIN = "39cc3fc3ed608fff800220445bad9eb1738516f8"


def fetch(url, bound):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=30) as resp:
                body = resp.read(bound + 1)
            if len(body) > bound:
                raise ValueError("Exceeded size cap")
            return body
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1+attempt)


def materialize(work):
    roster = []
    for category, n in [("api_integration",23),("code_generation",32),("data_processing",16)]:
        pages = json.loads(fetch(f"https://huggingface.co/api/datasets/{NAME}/tree/{PIN}/session/{category}?limit=500",524288))
        category_rows = [p for p in pages if p["type"]=="file" and p["path"].endswith(".jsonl")
                         and p["size"]<=1572864]
        roster.extend(sorted(category_rows,key=lambda p:sha256(p["path"].encode()).hexdigest())[:n])
    assert len(roster)==71 and sum(r["size"] for r in roster)==9170294
    work.mkdir(parents=True,exist_ok=True)

    def one(row):
        key = sha256(row["path"].encode()).hexdigest()
        dst = work / (key+".jsonl")
        target = row["size"]
        data = dst.read_bytes() if dst.exists() else fetch(f"https://huggingface.co/datasets/{NAME}/resolve/{PIN}/"+row["path"],target)
        assert len(data)==target
        if "lfs" in row:
            assert sha256(data).hexdigest()==row["lfs"]["oid"]
        else:
            assert sha1(f"blob {target}\0".encode()+data).hexdigest()==row["oid"]
        if not dst.exists():
            dst.write_bytes(data)
        return [key,row["path"].split("/")[1],target,sha256(data).hexdigest()]

    with ThreadPoolExecutor(max_workers=5) as pool:
        selected = sorted(pool.map(one,roster))
    (work / "receipts.json").write_text(json.dumps(selected),encoding="utf8")
    return selected


if __name__=="__main__":
    print(len(materialize(Path(sys.argv[1]))))
