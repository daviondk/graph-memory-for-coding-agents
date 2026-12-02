"""Publish the hash-only inference seal before grading any source relevance."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent


def main(verify):
    with gzip.open(ROOT/"packs.json.gz", "rt", encoding="utf-8") as f:
        plan=json.load(f)
    runtime=json.loads((ROOT/"runtime.json").read_bytes())
    rows=[json.loads(line) for line in (ROOT/"answers.jsonl").read_bytes().splitlines()]
    assert sorted(plan["packs"])==[r["pack"] for r in rows]
    assert all(r["digit"] in (1,2,3,4,5) or r["digit"] is None and len(r["errors"])==3 for r in rows)
    assert all(runtime["min_tokens"]<=r["input_tokens"]<=runtime["max_tokens"] for r in rows)
    assert runtime["model_sha256"]==plan["model_sha"]
    hashes={file:hashlib.sha256((ROOT/file).read_bytes()).hexdigest()
            for file in ("answers.jsonl","runtime.json","packs.json.gz")}
    out=(json.dumps(hashes,sort_keys=True,indent=2)+"\n").encode()
    file=ROOT/"output-seal.json"
    if verify:
        assert file.read_bytes()==out
    else:
        file.write_bytes(out)
    print(hashes, len(rows), sum(r["digit"] is not None for r in rows))


if __name__=="__main__":
    main("--verify" in sys.argv)

