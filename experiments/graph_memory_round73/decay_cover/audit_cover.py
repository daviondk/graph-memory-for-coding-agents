"""Instrument the conditional expression, outside timed runs, and inspect four stored layouts."""
from contextlib import closing
from pathlib import Path
import tempfile

from cover import HERE, PLANS, build, open_read
from study_cover import load, rank, save


def audit(check):
    records=load()
    result={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".cover-audit-") as directory:
        for plan in PLANS:
            path=Path(directory)/(plan+".sqlite")
            build(path,records,plan)
            totals=dict(queries=0, conditional_payload_evaluations=0, file_values=0, empty=0)
            with closing(open_read(path)) as db:
                hit=[0]
                def seen(data):
                    hit[0]+=1
                    return data
                db.create_function("observed_payload",1,seen)
                for op,(_,_,history,_,_) in enumerate(records,1):
                    by_id=db.execute("SELECT slot FROM action WHERE id=?",(op,)).fetchone()[0]
                    if plan=="baseline":
                        value,blob=None,db.execute("SELECT observed_payload(payload) FROM snapshot WHERE id=?",(by_id,)).fetchone()[0]
                    elif plan=="answer":
                        value=db.execute("SELECT answer FROM action WHERE id=?",(op,)).fetchone()[0]
                        blob=None
                    elif plan=="snapshot_hint":
                        value,blob=db.execute(
                            "SELECT hint, CASE WHEN hint IS NULL THEN observed_payload(payload) END FROM snapshot WHERE id=?",
                            (by_id,)).fetchone()
                    else:
                        value,blob=db.execute(
                            """SELECT hint, CASE WHEN hint IS NULL THEN
                            (SELECT observed_payload(payload) FROM snapshot WHERE id=action.slot)
                            END FROM action WHERE id=?""",(op,)).fetchone()
                    truth=rank(list(reversed(history)))[:1]
                    if blob is None:
                        assert (int.from_bytes(value,"little") if value is not None else None)==(truth[0] if truth else None)
                    else:
                        assert value is None
                        h,width=blob[:2]
                        pos=2+2*h
                        decoded=[]
                        for i in range(h):
                            count=int.from_bytes(blob[2+2*i:4+2*i],"little")
                            decoded.append([int.from_bytes(blob[j:j+width],"little") for j in range(pos,pos+count*width,width)])
                            pos+=count*width
                        assert pos==len(blob) and rank(decoded)[:1]==truth
                    totals["queries"]+=1
                    totals["file_values"]+=bool(truth)
                    totals["empty"]+=not truth
                totals["conditional_payload_evaluations"]=hit[0]
                expected=sum(not h or len(h[-1])!=1 for _,_,h,_,_ in records)
                assert hit[0]==(len(records) if plan=="baseline" else 0 if plan=="answer" else expected)
                result[plan]=totals
    save("audit.json",result,check)
    print(result)


if __name__=="__main__":
    import sys
    audit("--verify" in sys.argv)

