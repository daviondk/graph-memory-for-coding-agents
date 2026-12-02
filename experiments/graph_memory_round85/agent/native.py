"""Inside an isolated offline Linux container. Run archived author tests natively."""
import base64
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

def pytest_run():
    import pytest
    states={}
    nodes=[]
    collection=[]
    class Receipt:
        def pytest_collection_finish(self,session):
            nodes.extend(item.nodeid for item in session.items)
        def pytest_collectreport(self,report):
            if report.failed:
                collection.append(str(report.longrepr)[-1500:])
        def pytest_runtest_logreport(self,report):
            if report.failed or (report.when=="call" and states.get(report.nodeid)!="failed") or (report.skipped and report.nodeid not in states):
                states[report.nodeid]=report.outcome
    outcome=pytest.main(["-q","--disable-warnings","-p","no:cacheprovider","--tb=no",*sys.argv[2:]],plugins=[Receipt()])
    Path("/work/result.json").write_text(json.dumps(dict(exit=int(outcome),nodes=nodes,states=states,
                  collection=collection,python=sys.version,pytest=pytest.__version__)))

def driver():
    obj=json.loads(gzip.decompress(sys.stdin.buffer.read()))
    script=Path("/work/native.py")
    script.write_text(obj["runner"])
    outputs={}
    for name,overlay in obj["versions"].items():
        with tempfile.TemporaryDirectory(dir="/work") as tmp:
            root=Path(tmp)
            for path,text in {**obj["base"],**overlay,**obj["test_sources"]}.items():
                assert not Path(path).is_absolute() and ".." not in Path(path).parts
                p=root/path
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(text,encoding="utf-8")
            env=dict(os.environ,PYTHONPATH=str(root),PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",PYTHONDONTWRITEBYTECODE="1",HOME=str(root))
            out=Path("/work/result.json")
            out.unlink(missing_ok=True)
            try:
                proc=subprocess.run([sys.executable,str(script),"pytest",*obj["test_paths"]],cwd=root,env=env,
                                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=140)
                if out.is_file():
                    outputs[name]=json.loads(out.read_bytes())
                else:
                    outputs[name]={"error":"no pytest receipt","exit":proc.returncode,"log":proc.stdout[-1400:].decode(errors="replace")}
            except subprocess.TimeoutExpired:
                outputs[name]={"error":"140 s timeout"}
    print("R85_NATIVE_RESULT "+base64.b64encode(gzip.compress(json.dumps(outputs).encode(),mtime=0)).decode())

if __name__=="__main__":
    pytest_run() if len(sys.argv)>1 and sys.argv[1]=="pytest" else driver()

