"""Create a deterministic, self-contained runtime ZIP and run it outside the repository."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

HERE = Path(__file__).resolve().parent
MEMBERS = ("README.md","demo.py","examples.sqlite","index.html")


def archive():
    stream = BytesIO()
    with zipfile.ZipFile(stream,"w") as bundle:
        for name in MEMBERS:
            spec = zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            spec.create_system = 3
            spec.external_attr = 0o100644 << 16
            spec.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(spec,(HERE/name).read_bytes())
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    payload = archive()
    destination = HERE/"graph-memory-demo.zip"
    if args.verify:
        assert payload == destination.read_bytes()
    else:
        destination.write_bytes(payload)
    with TemporaryDirectory(dir=HERE) as tmp:
        with zipfile.ZipFile(BytesIO(payload)) as bundle:
            assert tuple(bundle.namelist()) == MEMBERS and bundle.testzip() is None
            bundle.extractall(tmp)
        for k in (0,1,8):
            completed = subprocess.run([sys.executable,"-I","-B","demo.py","explain",
                                        "--case","w3lib","--advance",str(k)],cwd=tmp,
                                       capture_output=True,check=True)
            data = json.loads(completed.stdout)
            assert data["advance"] == k and data["ranks"]["count"]["matched"]
    print(f"PASS: {len(payload)} bytes, SHA-256 {sha256(payload).hexdigest()}, isolated CLI.")


if __name__=="__main__":
    main()
