"""Fetch the MIT-licensed evaluator and the locked prebuilt runtime; no npm lifecycle scripts."""
import argparse
import base64
import hashlib
import io
import json
import platform
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path, PurePosixPath

SHA = "2585acb73ad2140dc4f57e5a726b45675f508015"
REPO = "thebasedcapital/brainbox"
FILES = ["src/eval/trajectory.ts", "src/eval/baselines.ts", "src/eval/metrics.ts", "src/eval/replay.ts",
         "src/db.ts", "src/hebbian.ts", "src/embeddings.ts", "src/snippets.ts",
         "src/eval/sources.ts", "paper/evidence.json", "package.json", "package-lock.json", "LICENSE"]


def get(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"BrainBox-reproduction/1.0"}),timeout=90) as response:
                return response.read()
        except OSError:
            if attempt==3:
                raise
            time.sleep(2**attempt)


def install(root):
    tree = json.loads(get(f"https://api.github.com/repos/{REPO}/git/trees/{SHA}?recursive=1"))["tree"]
    blobs = {blob["path"]:blob["sha"] for blob in tree}
    for path in FILES:
        target = root/path
        data = target.read_bytes() if target.exists() else get(f"https://raw.githubusercontent.com/{REPO}/{SHA}/{path}")
        digest = hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
        if digest != blobs[path]:
            raise RuntimeError(f"Git blob mismatch: {path}")
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(data)
    lock = json.loads((root/"package-lock.json").read_bytes())["packages"]
    platform_tag = subprocess.check_output(["node","-p","process.platform+'-'+process.arch"],text=True).strip()
    for package in ["better-sqlite3","web-tree-sitter","sqlite-vec"]:
        pkg = lock["node_modules/"+package]
        data = get(pkg["resolved"])
        if "sha512-"+base64.b64encode(hashlib.sha512(data).digest()).decode() != pkg["integrity"]:
            raise RuntimeError(f"npm integrity mismatch: {package}")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for entry in tar:
                if not entry.isfile():
                    continue
                path = PurePosixPath(entry.name)
                if path.parts[0]!="package" or ".." in path.parts:
                    raise RuntimeError("Unsafe tar path")
                name = str(path.relative_to("package"))
                if package=="better-sqlite3" and not (name.startswith("lib/") or name in {"package.json","LICENSE",f"prebuilds/{platform_tag}.node"}):
                    continue
                if package=="web-tree-sitter" and name not in {"tree-sitter.js","web-tree-sitter.js","package.json","LICENSE"}:
                    continue
                target = root/"node_modules"/package/name
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(tar.extractfile(entry).read())
        print(package,pkg["version"],flush=True)
    js = """const fs=require('node:fs');const ts=require('node:module').stripTypeScriptTypes;
for(const name of process.argv.slice(1)) fs.writeFileSync(name.slice(0,-3)+'.js',ts(fs.readFileSync(name,'utf8'),{mode:'transform'}));"""
    subprocess.run(["node","--disable-warning=ExperimentalWarning","-e",js,*[str(root/p) for p in FILES if p.endswith(".ts")]],check=True)
    subprocess.run(["node","--input-type=module","-e","import {openDb} from './src/db.js';import {replay} from './src/eval/replay.js';const db=openDb(':memory:');db.close();console.log(typeof replay)"], cwd=root,check=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime",type=Path)
    install(parser.parse_args().runtime.resolve())
