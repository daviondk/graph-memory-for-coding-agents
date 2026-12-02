"""Read only requested parquet columns from the pinned test release in RAM."""
import hashlib
import io
import json
from urllib.request import urlopen
import pyarrow.parquet as pq

REV="802411c3010cb00d1b05bad57ca77365a3c699d6"
FILENAME="test-00000-of-00001-9c49eeff30aacaa8.parquet"
URL=f"https://huggingface.co/datasets/deepmind/code_contests/resolve/{REV}/data/{FILENAME}"
SIZE=63077400
PUBLIC=["name","description","public_tests","cf_index","cf_rating","cf_tags","source"]
def get(cols):
    with urlopen(URL,timeout=60) as f:raw=f.read()
    assert len(raw)==SIZE
    return hashlib.sha256(raw).hexdigest(),pq.read_table(io.BytesIO(raw),columns=cols).to_pylist()

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument("phase",choices=["inspect","public","private"])
    phase=parser.parse_args().phase
    fields=PUBLIC if phase!="private" else ["name","private_tests"]
    sha,rows=get(fields)
    if phase=="inspect":
        print(sha,len(rows))
        from collections import Counter
        print(Counter(r["cf_index"] for r in rows))
        for r in rows:
            if r["cf_index"] not in ("A","B","A1","A2","B1","B2","C"):continue
            print(r["name"],r["cf_rating"],r["cf_tags"],len(r["public_tests"]["input"]))
    else:
        print(json.dumps({"sha256":sha,"rows":rows},ensure_ascii=True,separators=(",",":")))
