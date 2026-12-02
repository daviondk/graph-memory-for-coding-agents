"""Compare every displayed ordered answer and SQLite key/BLOB with the unpackaged study code."""
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
FILES=("fixture.json","contrast.json")


def original(data):
    sys.path.insert(0,str(HERE.parent/"hybrid"))
    from layout import Hybrid, InternPool
    from row_storage import CompleteRows,RawPool
    from cache import Cache
    from routes import Client
    from server import Server

    class Observed(Server):
        def query(self,q):
            rows=super().query(q)
            self.returned.extend([key.hex(),body.hex()] for key,body in rows)
            return rows

    states={"HybridLRU":("PlusByte",Hybrid("LRU")),"PlusBoth":("PlusByte",CompleteRows("PlusByte",128)),
            "QueryMemo":("PlusByte",Cache("QueryMemo",128)),"UniformBoth":("UniformParts",CompleteRows("UniformParts",128)),
            "RawPool":("Fused",RawPool(128)),"InternPool":("Fused",InternPool(128))}
    result={}
    for mode,(codec,state) in states.items():
        db=Observed(codec)
        writer=Client(codec)
        try:
            for idx,(words,queries) in enumerate(data):
                row=tuple(words)
                state.write(row)
                db.write(idx,row,writer.write(row,replies=True))
                for step,q in queries:
                    before=db.metrics["selects"]
                    db.returned=[]
                    found=state.read(q,db)
                    result.setdefault(str(step),{})[mode]=[db.metrics["selects"]-before,db.returned,
                                                           [[i,list(r)] for i,r in found]]
        finally:
            db.db.close()
    return result


def packaged(data):
    from engine import replay
    return {str(e["step"]):{name:[receipt["selects"],[[r["key"],r["blob"]] for r in receipt["returned"]],
                                  [[r["source"],r["words"]] for r in e["answer"]]]
                           for name,receipt in e["plans"].items()} for e in replay(data)}


if __name__=="__main__":
    inputs=[json.loads((HERE/file).read_text(encoding="utf-8"))["records"] for file in FILES]
    if sys.argv[1:]==["--packaged"]:
        print(json.dumps([packaged(rows) for rows in inputs],separators=(",",":")))
    else:
        child=subprocess.check_output([sys.executable,"-B",str(Path(__file__).resolve()),"--packaged"])
        baseline=[original(rows) for rows in inputs]
        assert json.loads(child)==baseline
        print(sum(len(v) for session in baseline for v in session.values()),
              "prefix/plan comparisons match original SQL counts, key bytes, BLOB bytes and ordered file IDs.")
