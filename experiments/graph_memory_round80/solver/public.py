"""Run issue examples without the hidden evaluation patch, recording project function calls."""
import base64
import json
import subprocess
from common import IMAGES, h
from probes import PROBES

INNER = r'''
import base64,collections,contextlib,hashlib,io,json,os,pathlib,shutil,subprocess,sys
d=json.load(sys.stdin)
root=pathlib.Path("/tmp/checkout")
original=pathlib.Path("/"+d["module"])
shutil.copytree(original, root, ignore=shutil.ignore_patterns(".git","__pycache__",".pytest_cache",".tox",".venv"))
os.chdir(root)
sys.path[:0]=[str(root/"src"),str(root)]
for path,digest in d["modules"].items():
    assert hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()==digest,path
if d["patch"]:
    patch=pathlib.Path("/tmp/candidate.diff")
    patch.write_bytes(base64.b64decode(d["patch"]))
    subprocess.run(["git","apply","--no-index","--whitespace=nowarn",str(patch)],check=True)
namespace={}
exec(d["probe"],namespace)
package=sys.modules[d["module"]]
assert pathlib.Path(package.__file__).resolve().is_relative_to(root) if hasattr(pathlib.Path,"is_relative_to") else str(pathlib.Path(package.__file__).resolve()).startswith(str(root)+"/")
seen=collections.Counter()
prefix=str(root)+"/"
def trace(frame, event, arg):
    if event=="call" and frame.f_code.co_filename.startswith(prefix):
        filename=frame.f_code.co_filename[len(prefix):]
        if filename in d["modules"] and not frame.f_code.co_name.startswith("<"):
            seen[filename+":"+str(frame.f_code.co_firstlineno)]+=1
with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()) as out:
    sys.setprofile(trace)
    try:
        result=namespace["measure"]()
    finally:
        sys.setprofile(None)
print("R80_PUBLIC_RESULT "+json.dumps(dict(checks=result,covered=seen,stdout=out.getvalue(),stderr=err.getvalue()),sort_keys=True))
'''

def execute(iid, modules, diff):
    module = iid.split("__")[1].rsplit("-", 1)[0]
    digest = "sha256:" + IMAGES[iid]
    args = ["docker", "run", "--rm", "--pull=never", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
            "--pids-limit", "160", "--memory", "1024m", "--cpus", "2", "--tmpfs", "/tmp:rw,exec,size=256m",
            "-e", "HOME=/tmp", "-i", digest, "python", "-B", "-c", INNER]
    data = dict(module=module, modules=modules, patch=base64.b64encode(diff.encode()).decode(), probe=PROBES[iid])
    run = subprocess.run(args, input=json.dumps(data).encode(), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, timeout=160)
    stdout = run.stdout.decode("utf8", errors="replace")
    if run.returncode or "R80_PUBLIC_RESULT " not in stdout:
        raise RuntimeError(stdout[-3000:])
    record = json.loads(stdout.split("R80_PUBLIC_RESULT ")[-1])
    assert len(record["checks"]) == 2 and all(type(value) is bool for name, value in record["checks"])
    return dict(image=digest, patch_sha=h(diff), probe_sha=h(PROBES[iid]), raw=stdout, **record)
