"""Prediction replay from a range-read member of the pinned Agentless release."""
import argparse
from collections import defaultdict
import gzip
import io
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "official"))
from predict import METHODS, Memory, digest, key_parts

SIZE = 1222050161
URL = "https://github.com/OpenAutoCoder/Agentless/releases/download/v1.5.0/agentless_swebench_verified.zip"
MEMBER = "agentless_swebench_verified/file_level/"
HASH = "8a837ff4db6b1a608260222a468f99efda5f6b395671adcb1d70c9a16c14a02d"
CONFIG_HASH = "3e53c05c48c64c2369f47509ecf70a34076834bd45c4f93fbd62f902badc00b4"


def pack(rows):
    return b"".join((json.dumps(x, separators=(",", ":"), ensure_ascii=True) + "\n").encode() for x in rows)


def get_rows(path):
    return [json.loads(r) for r in gzip.decompress(path.read_bytes()).splitlines()]


def save(name, raw):
    (ROOT / name).write_bytes(gzip.compress(raw, mtime=0))
    return digest(raw)


class RemoteZip(io.RawIOBase):
    def __init__(self):
        import requests
        self.session = requests.Session()
        response = self.session.get(URL, allow_redirects=False, timeout=30)
        response.raise_for_status()
        self.signed = response.headers["Location"]
        self.pos = 0

    def tell(self):
        return self.pos

    def seekable(self):
        return True

    def seek(self, offset, whence=0):
        self.pos = offset + (self.pos if whence == 1 else SIZE if whence == 2 else 0)
        return self.pos

    def read(self, size=-1):
        size = min(SIZE-self.pos if size < 0 else size, SIZE-self.pos)
        if size <= 0:
            return b""
        start = self.pos
        end = start + size - 1
        with self.session.get(self.signed, stream=True, timeout=30, headers={
                "Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}) as response:
            if response.status_code != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{SIZE}":
                raise OSError("Requested byte range was not honored")
            self.pos += size
            return response.content

    def close(self):
        self.session.close()
        super().close()


def fetch_projection():
    with RemoteZip() as remote, zipfile.ZipFile(remote) as archive:
        config = archive.read(MEMBER + "args.json")
        raw = archive.read(MEMBER + "loc_outputs.jsonl")
    assert digest(config) == CONFIG_HASH and digest(raw) == HASH
    into_lite = {r["id"] for r in get_rows(ROOT.parent / "official/inputs.jsonl.gz")}
    out = []
    for r in map(json.loads, raw.splitlines()):
        key, files = r["instance_id"], r["found_files"]
        assert isinstance(files, list) and all(isinstance(f, str) for f in files) and len(files) == len(set(files))
        out.append({"id": key, "panel": "overlap" if key in into_lite else "disjoint", "files": files})
    assert len({r["id"] for r in out}) == len(out) == 500
    assert sum(r["panel"] == "disjoint" for r in out) == 407
    return sorted(out, key=lambda r: key_parts(r["id"]))


def replay(inputs):
    state = defaultdict(Memory)
    out = []
    for r in inputs:
        key, files = r["id"], r["files"]
        memory = state[(r["panel"], key_parts(key)[0])]
        orders = memory.rank(files)
        assert all(sorted(v) == list(range(len(files))) for v in orders.values())
        out.append({"id": key, "orders": orders})
        memory.write(files)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true", help="replay only from committed path inputs")
    args = parser.parse_args()
    if args.verify:
        inputs = get_rows(ROOT / "inputs.jsonl.gz")
        predicted = pack(replay(inputs))
        manifest = json.loads((ROOT / "prediction_manifest.json").read_text())
        assert digest(pack(inputs)) == manifest["inputs_jsonl_sha256"]
        assert predicted == gzip.decompress((ROOT / "predictions.jsonl.gz").read_bytes())
        assert digest(predicted) == manifest["predictions_jsonl_sha256"]
        print("Verified 500 path-only replays, 2500 rankings.")
        return
    inputs = fetch_projection()
    manifest = {"upstream_member_sha256": HASH, "upstream_config_sha256": CONFIG_HASH,
                "inputs_jsonl_sha256": save("inputs.jsonl.gz", pack(inputs)),
                "predictions_jsonl_sha256": save("predictions.jsonl.gz", pack(replay(inputs))),
                "total": len(inputs), "disjoint": 407, "overlap": 93, "methods": METHODS}
    (ROOT / "prediction_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(manifest)


if __name__ == "__main__":
    main()
