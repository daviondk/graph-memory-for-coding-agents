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
    import sys
    from util72 import IDS,digest
    phase=sys.argv[1]
    assert phase in ("public","private")
    fields=PUBLIC+["incorrect_solutions"] if phase=="public" else ["name","private_tests","solutions"]
    sha,rows=get(fields)
    assert sha=="aa426cbdb202bf8703b658bcb31fd1878ca7cfd33ca07d3b703dc94ca6a2b651"
    result={}
    for row in rows:
        key=row["name"].split(".")[0]
        if key not in IDS:continue
        label="incorrect_solutions" if phase=="public" else "solutions"
        submissions=row.pop(label)
        row["python3"]=[v for lang,v in zip(submissions["language"],submissions["solution"]) if lang==3]
        if phase=="private":
            tests=row.pop("private_tests"); pairs=list(zip(tests["input"],tests["output"],strict=True))
            eligible=[(i,x,y) for i,(x,y) in enumerate(pairs) if len(x)<=12000 and len(y)<=3000 and len(y.splitlines())<=256]
            selected=sorted(eligible,key=lambda a:digest(f"R72/private/{key}/{a[0]}"))[:16]
            row.update(selected=selected,total=len(pairs),eligible=len(eligible))
        result[key]=row
    print(json.dumps(result,ensure_ascii=True,separators=(",",":")))
