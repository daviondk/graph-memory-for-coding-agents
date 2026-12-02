"""Original VibeMemBench evaluate_instance; replace its shell transport with isolated offline Docker execution."""
import base64
import gzip
import importlib.util
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from cards import ARMS, EXP, HERE, TASKS, h, read, write

BENCH=Path("D:/CodexResearch/x20-official-vibe/VibeMemBench")
VENDOR=BENCH/"scripts/vendor"
PINS={"eval.py":"e580d953b75e5182a66ffd2fecfbf9c756dadd89db767cfd42bd251f956a7108",
      "log_parsers.py":"818560dab8da86cecc31cd9484a0f2b770359e59c51613316a391b58a73885e1",
      "swe_constants.py":"823dd1ef512d363ed5d4dce05d70f22d7f93b25722cda5b0971f17010f5168a5"}
IMAGES={"pallets__click-1915":"0f0434c582fd1c89647777b4250bb3c579e2d42577a3ca4d251f556445f9b666",
        "ipython__traitlets-670":"8b370634e78960e014e6b011059afd6e40511b158e66ee2994230c4e457e233a",
        "alteryx__woodwork-640":"c272baa5aa5925f73af651a9feb3505314a03a5b22f4f625a74d853be9f2868b"}
INNER=r'''import base64,hashlib,json,os,pathlib,shutil,subprocess,sys
d=json.load(sys.stdin);root=pathlib.Path("/tmp/checkout");os.environ["HOME"]="/tmp"
shutil.copytree(d["source"],root,ignore=shutil.ignore_patterns(".git","__pycache__",".pytest_cache",".tox",".venv"))
os.chdir(root);os.environ["PYTHONDONTWRITEBYTECODE"]="1";os.environ["PYTHONPATH"]=str(root/"src")+os.pathsep+str(root)
for filename,digest in d["modules"].items():
 assert hashlib.sha256(pathlib.Path(filename).read_bytes()).hexdigest()==digest, filename
for key in ["candidate","tests"]:
 diff=base64.b64decode(d[key],validate=True)
 if not diff:continue
 dest=pathlib.Path("/tmp")/(key+".diff");dest.write_bytes(diff)
 subprocess.run(["git","apply","--no-index","--whitespace=nowarn",str(dest)],check=True)
subprocess.run([sys.executable,"-B","-c","import "+d["module"]+" as m;from pathlib import Path;assert str(Path(m.__file__).resolve()).startswith('/tmp/checkout/')"],check=True)
sys.exit(subprocess.run([sys.executable,"-B","-m","pytest",*d["args"]]).returncode)
'''
def official():
    for name,pin in PINS.items():
        assert h((VENDOR/name).read_bytes())==pin
    sys.path.insert(0,str(VENDOR))
    spec=importlib.util.spec_from_file_location("author_eval",VENDOR/"eval.py")
    ev=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    return ev

def encode(s):
    return base64.b64encode(s.encode()).decode()

def run():
    import polars as pl
    assert all(h((HERE/f).read_bytes())==s for f,s in read("decision-seal.json").items())
    ev=official()
    decisions=read("decisions.json")
    sel=read("selection.json")["tasks"]
    cols=["instance_id","repo","base_commit","test_patch","FAIL_TO_PASS","PASS_TO_PASS","install_config"]
    rows=pl.scan_parquet(BENCH/"benchmark/test.parquet").filter(pl.col("instance_id").is_in(list(TASKS))).select(cols).collect().to_dicts()
    assert len(rows)==len(TASKS)
    results, logs = {}, {}
    for row in sorted(rows,key=lambda r:r["instance_id"]):
        iid=row["instance_id"]
        for col in ["install_config","FAIL_TO_PASS","PASS_TO_PASS"]:
            if isinstance(row[col],str):
                row[col]=json.loads(row[col])
        digest="sha256:"+IMAGES[iid]
        image_id=subprocess.check_output(["docker","image","inspect",digest,"--format","{{.Id}}"],text=True).strip()
        assert image_id==digest and row["base_commit"]==sel[iid]["base"]
        module=row["repo"].split("/")[-1]
        assert module in {"click","traitlets","woodwork"}
        def safe_run(image,workdir,patch_dir,patch_name,test_patch_name,test_cmds):
            assert image==digest and workdir=="/"+module and len(test_cmds)==1
            cmd=shlex.split(test_cmds[0])
            assert cmd[0]=="pytest"
            flags={"--no-header","-rA","--tb=line","--color=no","-p","no:cacheprovider","-W","ignore::DeprecationWarning","-q","-v","-vv"}
            assert all(v in flags or re.fullmatch(r"(?:[a-zA-Z_0-9]+/)*test_[A-Za-z0-9_]+\.py(?:::[A-Za-z0-9_]+)*",v) for v in cmd[1:]),cmd
            assert (Path(patch_dir)/patch_name).read_text("utf8").strip()==diff.strip()
            tests=(Path(patch_dir)/test_patch_name).read_text("utf8")
            assert tests==row["test_patch"].replace("\r\n","\n")
            data=dict(source=workdir,module=module,candidate=encode(diff),tests=encode(tests),args=cmd[1:],modules=sel[iid]["modules"])
            invoke=["docker","run","--rm","--pull=never","--network","none","--read-only","--cap-drop","ALL",
                    "--security-opt","no-new-privileges","--user","65534:65534","--pids-limit","160","--memory","1024m",
                    "--cpus","2","--tmpfs","/tmp:rw,exec,size=256m","-i",digest,"python","-B","-c",INNER]
            p=subprocess.run(invoke,input=json.dumps(data).encode(),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
            return p.returncode,p.stdout.decode("utf8","replace")
        outcomes, logs[iid], patches={}, {}, {}
        candidates={"base":""}|{m:decisions[iid][m]["patch"] for m in ARMS}
        for mode,diff in candidates.items():
            dh=h(diff)
            patches[mode]=dh
            if dh in outcomes:continue
            with tempfile.TemporaryDirectory() as td,patch.object(ev,"run_in_container",safe_run),patch.object(ev,"LOGS_DIR",Path(td)):
                start=time.perf_counter()
                scored=ev.evaluate_instance(row,digest,{"patch":diff or "\n"})
                raw=Path(scored["log_path"]).read_text("utf8")
                elapsed=round(time.perf_counter()-start,3)
            statuses=ev.get_parser(row["install_config"]["log_parser"])(raw)
            f,p=map(set,(row["FAIL_TO_PASS"],row["PASS_TO_PASS"]))
            assert f and p and not f&p
            if not (f|p)<=set(statuses):
                write("incomplete-native.json",dict(id=iid,arm=mode,exit=scored["exit_code"],tail=raw[-3500:]))
                raise RuntimeError(f"Incomplete native collection for {iid} {mode}")
            passed=set(scored["passed_actual"])
            outcomes[dh]=dict(resolved=scored["passed_match"],exit=scored["exit_code"],f2p=[len(f&passed),len(f)],
                              p2p=[len(p&passed),len(p)],unexpected=len(passed-(f|p)),statuses=statuses,elapsed_s=elapsed,log_sha=h(raw))
            logs[iid][dh]=raw
            print(iid,mode,outcomes[dh]["f2p"],outcomes[dh]["p2p"],scored["passed_match"],flush=True)
        results[iid]=dict(image_id=image_id,base_commit=row["base_commit"],test_patch_sha=h(row["test_patch"]),
             command=row["install_config"]["test_cmd"],parser=row["install_config"]["log_parser"],registered={"f2p":sorted(f),"p2p":sorted(p)},
             runs=outcomes,patches=patches)
    write("native-results.json",results)
    payload=json.dumps(logs,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()
    (HERE/"native-logs.json.gz").write_bytes(gzip.compress(payload,mtime=0))

if __name__=="__main__":
    run()
