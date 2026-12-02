"""Audit only field names, types and tool names in the structural discovery panel."""
from collections import Counter
import json
import sys
import source
from collect import messages

def schema():
    doc=source.stored("manifest.json.gz")
    _,mapping,ids=source.select(doc)
    groups={k:Counter() for k in ("top_level_shapes","formats","roles","tool_names","argument_shapes","message_keys_by_role","extra_keys_by_role","returncode_types","exit_status")}
    total=0
    for key in ids:
        raw,_=source.read_history(mapping[key],offline=True)
        groups["top_level_shapes"][",".join(sorted(raw)) if isinstance(raw,dict) else "array"]+=1
        groups["formats"][str(raw.get("trajectory_format")) if isinstance(raw,dict) else "array"]+=1
        for m in messages(raw):
            total+=1
            role=m.get("role","<none>")
            ext=m.get("extra") or {}
            groups["roles"][role]+=1
            for field in m:
                groups["message_keys_by_role"][role+"."+field]+=1
            for field in ext:
                groups["extra_keys_by_role"][role+"."+field]+=1
            if role=="tool":
                groups["returncode_types"][type(ext.get("returncode")).__name__]+=1
            if role=="exit":
                groups["exit_status"][str(ext.get("exit_status"))]+=1
            for t in m.get("tool_calls") or []:
                f=t["function"]
                groups["tool_names"][f["name"]]+=1
                args=json.loads(f["arguments"]) if isinstance(f["arguments"],str) else f["arguments"]
                groups["argument_shapes"][",".join(sorted(args)) if isinstance(args,dict) else type(args).__name__]+=1
    return dict(sessions=len(ids),messages=total,fields=groups)

if __name__=="__main__":
    data=schema()
    dst=source.HERE/"schema.json"
    if "--verify" in sys.argv:
        assert data==json.loads(dst.read_text())
    else:
        dst.write_text(json.dumps(data,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(data["sessions"],data["messages"],data["fields"]["formats"],data["fields"]["tool_names"])
