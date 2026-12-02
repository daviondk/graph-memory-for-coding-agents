"""Trace-line provenance of the only three v1 positives. Emits no source text or paths."""
import gzip
from hashlib import sha256
import json
import re
import shlex
import sys
from inventory import BASE,HERE,addr
from small_screen import CD,kind,evidence

CASES={
    "getmoto__moto-5893": {"search":[25],"write":[32],"test":[117]},
    "google__yamlfmt-17": {"search":[10],"write":[50],"test":[54,58]},
    "google__yamlfmt-36": {"search":[14],"write":[150],"test":[162,164]},
}


def inspect():
    doc=json.loads(gzip.decompress((HERE.parent/"manifest.json.gz").read_bytes()))
    output={}
    for path,size,oid,lfs in doc["items"]:
        key=path.split("/")[-2]
        if key not in CASES:continue
        data=(BASE/path).read_bytes()
        archive=json.loads(data)
        msgs=archive.get("messages") if isinstance(archive,dict) else archive
        rows=[]
        for role,indices in CASES[key].items():
            for i in indices:
                message=msgs[i];answer=msgs[i+1];calls=message["tool_calls"]
                assert len(calls)==1 and calls[0]["id"]==answer["tool_call_id"]
                args=json.loads(calls[0]["function"]["arguments"])
                original=args["command"].strip()
                pref=CD.match(original)
                cmd=(pref[2] if pref else original).strip()
                raw=answer["extra"].get("raw_output") or ""
                result={"i":i,"step":role,"explicit_root":bool(pref),"rc":answer["extra"].get("returncode"),
                        "raw_output_bytes":len(raw.encode()),"raw_output_sha256":sha256(raw.encode()).hexdigest()}
                if pref:
                    root=pref[1].strip("'\"")
                    result["known_repo_root"]=any(root==x or root.startswith(x+"/") for x in ("/testbed","/"+addr(key)[0][1]))
                if role=="test":
                    tool=kind(cmd)
                    result["family"]=tool
                    result["independent_marker"]=evidence(tool,raw) if tool else None
                if role=="search":
                    tokens=shlex.split(cmd)
                    result["family"]=tokens[0] if tokens[0] in ("grep","rg","find","git") else "other"
                    result["explicit_files_mode"]=any(t in ("--files","--files-with-matches","--with-filename","-H","-l") or (t.startswith("-") and not t.startswith("--") and ("H" in t or "l" in t)) for t in tokens)
                    result["pipeline"]="|" in tokens
                if role=="write":
                    name=cmd.split(None,1)[0]
                    result["family"]=name if name in ("sed","apply_patch","cat","python","python3") else "other"
                rows.append(result)
        output[key]=rows
    return output


if __name__=="__main__":
    result=inspect();file=HERE/"v1-positives.json"
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    if "--verify" in sys.argv:assert file.read_bytes()==data
    else:file.write_bytes(data)
    for k,rows in result.items():
        print(k,[(r["step"],r["family"],r.get("explicit_files_mode"),r.get("independent_marker"),r["explicit_root"]) for r in rows])

