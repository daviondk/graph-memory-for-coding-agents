"""Run locked patches and an unmodified control against the original author tests in isolated snapshots."""
import argparse
import base64
import gzip
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

import polars as pl
from inputs import HERE,TASKS,h,read,save

BENCH=Path("D:/CodexResearch/x20-official-vibe/VibeMemBench")
IMAGE={
    "pallets__click-1915":("sha256:0f0434c582fd1c89647777b4250bb3c579e2d42577a3ca4d251f556445f9b666","/click","click"),
    "ipython__traitlets-670":("sha256:8b370634e78960e014e6b011059afd6e40511b158e66ee2994230c4e457e233a","/traitlets","traitlets")}
INNER=r'''import base64,json,os,pathlib,shutil,subprocess,sys
d=json.load(sys.stdin);root=pathlib.Path("/tmp/checkout");os.environ["HOME"]="/tmp"
shutil.copytree(d["source"],root,ignore=shutil.ignore_patterns(".git","__pycache__",".pytest_cache",".tox",".venv"))
os.chdir(root);os.environ["PYTHONDONTWRITEBYTECODE"]="1";os.environ["PYTHONPATH"]=str(root/"src")+os.pathsep+str(root)
for key in ["candidate","tests"]:
    diff=base64.b64decode(d[key],validate=True)
    if not diff:continue
    dest=pathlib.Path("/tmp")/(key+".diff");dest.write_bytes(diff)
    p=subprocess.run(["git","apply","--no-index","--whitespace=nowarn",str(dest)])
    if p.returncode:sys.exit(90)
subprocess.run([sys.executable,"-B","-c","import "+d["module"]+" as m;from pathlib import Path;assert str(Path(m.__file__).resolve()).startswith('/tmp/checkout/')"],check=True)
sys.exit(subprocess.run([sys.executable,"-B","-m","pytest",*d["args"]]).returncode)
'''
def canonical_json(x):
    return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()
def run():
    seal=read("decision-seal.json")
    assert all(h((HERE/f).read_bytes())==v for f,v in seal["files"].items())
    sys.path.insert(0,str(BENCH/"scripts/vendor"))
    from log_parsers import parse_log_pytest
    assert h((BENCH/"scripts/vendor/log_parsers.py").read_bytes())=="818560dab8da86cecc31cd9484a0f2b770359e59c51613316a391b58a73885e1"
    all_dec=read("decisions.json")
    normalized=read("format-decisions.json")
    for iid in all_dec:
        all_dec[iid].update({"format_"+a:d for a,d in normalized[iid].items()})
    columns=["instance_id","base_commit","patch","test_patch","FAIL_TO_PASS","PASS_TO_PASS","install_config"]
    records=pl.scan_parquet(BENCH/"benchmark/test.parquet").filter(pl.col("instance_id").is_in(list(TASKS))).select(columns).collect().to_dicts()
    results={};logs={}
    for task in records:
        iid=task["instance_id"];digest,source,mod=IMAGE[iid]
        image_id=subprocess.check_output(["docker","image","inspect",digest,"--format","{{.Id}}"],text=True).strip()
        assert image_id==digest and TASKS[iid]["base"]==task["base_commit"]
        config=task["install_config"]
        if isinstance(config,str):config=json.loads(config)
        parsed=shlex.split(config["test_cmd"])
        assert parsed[0]=="pytest" and all(re.fullmatch(r"[a-zA-Z0-9_./:\-=]+",v) for v in parsed)
        # Allow only the checked pytest flags and ordinary relative Python test targets.
        allowed={"--no-header","-rA","--tb=line","--color=no","-p","no:cacheprovider","-W","ignore::DeprecationWarning","-q","-v","-vv"}
        assert all(v in allowed or re.fullmatch(r"(?:[a-zA-Z_0-9]+/)*test_[A-Za-z0-9_]+\.py(?:::[A-Za-z0-9_]+)*",v) for v in parsed[1:]),"Unexpected pytest arg"
        tests=task["test_patch"]; expected=task["FAIL_TO_PASS"];reg=task["PASS_TO_PASS"]
        if isinstance(expected,str):expected=json.loads(expected)
        if isinstance(reg,str):reg=json.loads(reg)
        f=set(expected);p=set(reg);assert not f&p and f and p
        gold=sorted({line[4:].split("\t")[0].removeprefix("a/") for line in task["patch"].splitlines() if line.startswith("--- ")})
        patches={"base":""}|{m:c["patch"] for m,c in all_dec[iid].items()}
        outcomes={};logs[iid]={};commands={};refs={}
        for mode,diff in patches.items():
            dh=h(diff);refs[mode]=dh
            if dh in outcomes:continue
            if diff:
                paths=[x[4:].partition("\t")[0] for x in diff.splitlines() if x.startswith(("--- ","+++ "))]
                assert len(paths)==2 and all(x[2:]==all_dec[iid][mode]["file"] for x in paths)
            payload=dict(source=source,module=mod,candidate=base64.b64encode(diff.encode()).decode(),
                         tests=base64.b64encode(tests.encode()).decode(),args=parsed[1:])
            cmd=["docker","run","--rm","--pull=never","--network","none","--cap-drop","ALL","--security-opt","no-new-privileges",
                 "--read-only","--user","65534:65534","--pids-limit","160","--memory","768m","--cpus","2","--tmpfs","/tmp:rw,exec,size=128m",
                 "-i",digest,"python","-B","-c",INNER]
            start=time.perf_counter()
            cp=subprocess.run(cmd,input=canonical_json(payload),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=170)
            text=cp.stdout.decode("utf8","replace");elapsed=round(time.perf_counter()-start,3)
            statuses=parse_log_pytest(text);passed={k for k,s in statuses.items() if s=="PASSED"}
            complete=set(statuses)>=f|p
            if not complete:
                save("incomplete-native.json",dict(id=iid,arm=mode,exit=cp.returncode,diagnostic=text[-3000:]))
                raise RuntimeError(f"Native test set incomplete, {iid}/{mode} exit {cp.returncode}.")
            item=dict(f2p=[len(f&passed),len(f)],p2p=[len(p&passed),len(p)],resolved=passed==f|p and cp.returncode==0,
                      exit_code=cp.returncode,complete=complete,statuses=statuses,elapsed_s=elapsed,log_sha=h(text))
            outcomes[dh]=item;logs[iid][dh]=text
            print(iid,mode,item["f2p"],item["p2p"],item["resolved"],flush=True)
        results[iid]=dict(image_id=image_id,base_commit=task["base_commit"],test_patch_sha=h(tests),args=parsed,
                          registered=dict(f2p=sorted(f),p2p=sorted(p)),official_old_paths=gold,runs=outcomes,patches=refs,
                          chosen_is_gold={m:c["file"] in gold for m,c in all_dec[iid].items()})
    save("native-results.json",results)
    (HERE/"native-logs.json.gz").write_bytes(gzip.compress(canonical_json(logs),mtime=0))
if __name__=="__main__":run()
