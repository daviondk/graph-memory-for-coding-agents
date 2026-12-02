"""Read the pinned Windows wheel into RAM; materialize bindings and DLL only on local D."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import zipfile
from urllib.request import urlopen

HERE=Path(__file__).resolve().parent
LOCAL=HERE/".local"
VERSION="4.15.4.0"
WHEEL_SHA="00e35b02632ed085ea8199fb230f6015e6fc40554a6680c097bd5f060e827431"


def main():
    with urlopen(f"https://pypi.org/pypi/z3-solver/{VERSION}/json",timeout=30) as resp:
        meta=json.load(resp)
    file,=[r for r in meta["urls"] if r["digests"]["sha256"]==WHEEL_SHA]
    assert file["filename"].endswith("win_amd64.whl")
    with urlopen(file["url"],timeout=40) as resp:
        body=resp.read(file["size"]+1)
    assert len(body)==file["size"] and hashlib.sha256(body).hexdigest()==WHEEL_SHA
    extracted=[]
    with zipfile.ZipFile(io.BytesIO(body)) as wheel:
        for i in wheel.infolist():
            parts=i.filename.split("/")
            if parts[0]=="z3" and (len(parts)==2 and i.filename.endswith(".py") or parts[1:]==["lib","libz3.dll"]):
                extracted.append(i)
        assert any(i.filename.endswith("libz3.dll") for i in extracted)
        free=shutil.disk_usage(HERE).free
        additional=sum(i.file_size for i in extracted if not (LOCAL/i.filename).exists())
        if free<additional+5_000_000:
            raise OSError("insufficient free disk for new library files")
        checks={}
        for i in extracted:
            path=LOCAL/i.filename
            value=wheel.read(i)
            digest=hashlib.sha256(value).hexdigest()
            if path.exists():
                assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
            else:
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(value)
            checks[i.filename]=dict(bytes=len(value),sha256=digest)
    receipt=dict(package=VERSION,wheel=file["filename"],wheel_sha256=WHEEL_SHA,wheel_bytes=len(body),
                 installed=sum(s["bytes"] for s in checks.values()),files=checks)
    (HERE/"library.json").write_text(json.dumps(receipt,sort_keys=True,indent=2)+"\n",encoding="utf-8")
    print(receipt["installed"],"installed bytes;",shutil.disk_usage(HERE).free,"free")


if __name__=="__main__":
    main()
