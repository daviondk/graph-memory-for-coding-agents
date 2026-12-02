"""Rebuild the small public fixture from the already sealed Cursor3 trace."""
import argparse
from collections import Counter
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"shared"/"history"))
from freeze_history import sources


def build():
    for panel,sid,task,project,rows in sources():
        if panel!="Cursor3":
            continue
        cases={}
        for i,(current,calls) in enumerate(rows):
            hist=[row for row,_ in rows[:i+1]]
            wide=any(len(row)>=5 for row in hist)
            for step,q in calls:
                matches=[n for n,words in enumerate(hist) if q in words]
                wide_match=any(len(hist[n])>=5 for n in matches)
                if matches and i not in matches and wide_match:
                    cases.setdefault("old",[i,step,q])
                if len(matches)>=2 and wide_match:
                    cases.setdefault("multiple",[i,step,q])
                if not matches and wide:
                    cases.setdefault("empty",[i,step,q])
        if len(cases)==3 and len({c[1] for c in cases.values()})==3:
            return dict(run=panel,session=sid,task=task,project=project,cases=cases,
                        records=[[list(words),calls] for words,calls in rows])
    raise RuntimeError("no session meets fixture criteria")


def generate(verify):
    p=HERE/"fixture.json"
    data=(json.dumps(build(),separators=(",",":"),sort_keys=True)+"\n").encode()
    if verify:
        if p.read_bytes()!=data:
            raise ValueError("fixture differs from the original frozen projection")
        # Independently replay the same cases through the archived general/ operator.
        spec=importlib.util.spec_from_file_location("viewer_runtime",HERE/"engine.py")
        viewer=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(viewer)
        sys.path.insert(0,str(HERE.parent/"general"))
        from routes import Client
        from server import Server
        for case in viewer.CASES:
            last,step,q=viewer.CATALOG["cases"][case]
            for scope in viewer.SCOPES:
                indices=[last] if scope=="latest" else list(range(last+1))
                for mode in viewer.PLANS:
                    c,db=Client(mode),Server(mode)
                    try:
                        for i in indices:
                            words=tuple(viewer.CATALOG["records"][i][0])
                            db.write(i,words,c.write(words,True))
                        found={indices[k]:v for k,v in c.local(q,Counter()).items()}
                        rows=db.query(q) if c.route(q)[0] else []
                        for key,body in rows:
                            i=int.from_bytes(key,"big")
                            found[i]=c.decode(indices.index(i),q,body)
                        state=viewer.world(case,scope,mode)
                        actual=next(item for item in state["plans"] if item["name"]==mode)
                        assert (actual["selects"],actual["rows"],actual["blob_bytes"],actual["key_bytes"])==(
                            db.metrics["selects"],len(rows),sum(len(b) for _,b in rows),sum(len(k) for k,_ in rows))
                        assert found=={x["source"]:tuple(int(v,16) for v in x["ids"]) for x in state["answer"]}
                    finally:
                        db.db.close()
    else:
        with p.open("xb") as f:
            f.write(data)
    print(sha256(data).hexdigest(),len(data),"bytes")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    generate(cli.parse_args().verify)
