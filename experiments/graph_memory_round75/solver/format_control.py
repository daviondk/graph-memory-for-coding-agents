"""A pre-grading sensitivity restoring unambiguous LF boundaries in model-produced JSON."""
from pathlib import Path
import json
import runpy
import sys
from inputs import HERE,TASKS,read,save,h
strict=runpy.run_path(str(HERE/"solve.py"),run_name="strict_replay")["make_patch"]
def build():
    decisions=read("decisions.json");calls=read("calls.json");out={}
    for iid,arms in decisions.items():
        out[iid]={}
        for arm,d in arms.items():
            value=dict(d);out[iid][arm]=value
            if not d["edit_call"]:continue
            raw=calls[d["edit_call"]]["text"]
            try:
                edits=json.loads(raw)
                for edit in edits:edit["lines"]=[v for line in edit["lines"] for v in line.split("\n")]
            except (ValueError,KeyError,AttributeError,TypeError):
                continue
            p=d["file"];txt=(TASKS[iid]["src"]/p).read_text("utf8")
            patch,status=strict(txt,p,{k:True for k in d["visible"]},json.dumps(edits))
            value["patch"]=patch;value["status"]=status
    return out
if __name__=="__main__":
    result=build()
    if "--verify" in sys.argv:assert read("format-decisions.json")==result
    else:save("format-decisions.json",result)
    print({t:{a:(v["status"],len(v["patch"])) for a,v in arms.items()} for t,arms in result.items()})
