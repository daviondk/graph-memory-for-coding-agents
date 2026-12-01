import gzip
from hashlib import sha256
import json
from pathlib import Path
from urllib.request import Request, urlopen

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)

def dump(name,obj):
    data=(json.dumps(obj,ensure_ascii=True,sort_keys=True,indent=None if name.endswith(".gz") else 2)+"\n").encode()
    (HERE/name).write_bytes(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def get(url):
    with urlopen(Request(url,headers={"User-Agent":"agent-memory-benchmark"}),timeout=25) as response:
        return response.read()
