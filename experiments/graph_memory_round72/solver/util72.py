import gzip
import json
import os
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
LOCAL=HERE/".local"
ARROW=Path(os.environ.get("R72_ARROW_PYTHON","D:/CodexResearch/x20-bench-workspace/work/memory_session6/concord/venv/Scripts/python.exe"))
IDS=set("""1579_A 1579_E2 1579_F 1581_A 1581_B 1582_A 1582_B 1582_C 1591_A 1591_B 1591_C 1594_B 1598_A 1598_C 1604_A 1604_B 1604_C 1606_B 1606_C 1607_A 1607_B 1607_C 1607_D 1615_A 1615_B 1615_C 1617_C 1618_D 1619_A 1619_B 1619_C 1620_A 1622_A 1622_C 1623_A 1623_C""".split())
MODES=("plain","line","edge","conditional")
def digest(obj):
    return sha256(obj.encode() if isinstance(obj,str) else obj).hexdigest()


def read(name,root=HERE):
    buf=(root/name).read_bytes()
    return json.loads(gzip.decompress(buf) if name.endswith(".gz") else buf)


def write(name,obj,root=HERE,verify=False):
    data=(json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
    path=root/name
    if verify: assert read(name,root)==json.loads(data),name
    else: path.write_bytes(gzip.compress(data,mtime=0) if name.endswith(".gz") else data)


def upstream(phase):
    env=dict(os.environ,PYTHONIOENCODING="utf8")
    res=subprocess.run([str(ARROW),"-B","-X","utf8",str(HERE/"release.py"),phase],env=env,stdout=subprocess.PIPE,check=True)
    return json.loads(res.stdout)


def hashes(names):
    return {f:digest((HERE/f).read_bytes()) for f in names}


def verify_seal(name):
    for file,h in read(name).items():
        assert digest((HERE/file).read_bytes())==h,file


def normalized(out):
    return tuple(s.upper() if s.upper() in ("YES","NO") else s for s in out.split())
