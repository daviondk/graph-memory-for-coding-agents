"""Isolate candidate evaluation; neither public probes nor grading executes issue text."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import psutil
from design68 import HERE,content,h

def run(subject,source,args,expected):
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".probe-") as raw:
        work=Path(raw)
        (work/"python_programs").mkdir()
        (work/"python_programs/__init__.py").write_bytes(b"")
        (work/"probe.py").write_bytes((HERE/"probe.py").read_bytes())
        (work/subject).write_text(source,"utf8",newline="\n")
        # Graph algorithms use the released, deterministic Node helper.
        (work/"python_programs/node.py").write_bytes(content("python_programs/node.py"))
        env={k:os.environ[k] for k in ("SystemRoot","TEMP","TMP","PATH") if k in os.environ}
        inp=json.dumps(dict(args=args,selected=Path(subject).stem)).encode()
        with (work/"input").open("wb") as f:f.write(inp)
        start=time.monotonic();lim=None
        with (work/"input").open("rb") as data,(work/"output").open("wb") as output:
            proc=subprocess.Popen([sys.executable,"-I","-B",str(work/"probe.py")],cwd=work,env=env,stdin=data,stdout=output,stderr=subprocess.DEVNULL)
            obj=psutil.Process(proc.pid)
            while proc.poll() is None:
                if time.monotonic()-start>2.0:lim="timeout"
                try:
                    if obj.memory_info().rss>160*1024*1024:lim="memory_limit"
                except psutil.NoSuchProcess:break
                if lim:proc.kill();break
                time.sleep(.015)
            code=proc.wait()
        if lim or code: value=dict(kind=lim or "error",value=None)
        else:
            try:value=json.loads((work/"output").read_bytes())
            except (UnicodeDecodeError,ValueError):value=dict(kind="non_json_output",value=None)
    rendered=json.dumps(value["value"],ensure_ascii=True,separators=(",",":"),sort_keys=True)
    rep=(value["kind"],rendered)
    return dict(kind=value["kind"],observed=rendered[:100],signature=h(json.dumps(rep)),output_truncated=len(rendered)>100,
                match=bool(value["kind"]=="value" and value["value"]==expected))

def observations(path,proposed,examples):
    original=content(path).decode("utf8")
    rows=[]
    for i,(args,expected) in enumerate(examples):
        before=run(path,original,args,expected)
        after=run(path,proposed,args,expected) if proposed is not None else before
        rows.append(dict(index=i,before=before,after=after))
    return rows
