"""Independent bounded audit of both released databases on every latest-pinned mask of every session."""
from math import lcm
import sys
from physical import HERE,QUERY,answer,connect,frames,leading,lookup
from roster import h,read,write

def check(verify):
    raw,known=frames()
    files=("varint_raw","ordered_exact")
    dbs={p:connect(HERE/(p+".sqlite")) for p in files}
    measurements=read("measurements.json.gz")
    for p,db in dbs.items():
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        assert h((HERE/(p+".sqlite")).read_bytes())==measurements["files"][p]["sha"]
    counts=[0,0,0];query_digest=__import__("hashlib").sha256()
    for key,rows in raw.items():
        states={p:lookup(d,p,key) for p,d in dbs.items()}
        n=len(rows);factor=lcm(*(d for d,_ in rows));latest=1<<(n-1)
        support=set();counts[0]+=1
        for mask in range(latest,2*latest):
            scores={};last={}
            for j,(d,candidates) in enumerate(rows):
                if mask&1<<j:
                    for pos,x in enumerate(candidates):
                        scores[x]=scores.get(x,0)+factor//d;last[x]=(j,-pos)
            expected=sorted(scores,key=lambda x:(scores[x],*last[x]),reverse=True)[:3]
            for state in states.values():assert leading(state,mask,3)==expected
            counts[1]+=1;query_digest.update(repr((key,mask,expected)).encode())
            if len(expected)>=2:support.add(expected[1])
        for state in states.values():assert answer(state,latest,"second")==sorted(support)
        counts[2]+=len(support)
    for db in dbs.values():db.close()
    out=dict(sessions=counts[0],worlds=counts[1],second_memberships=counts[2],dbs=2,top3_checks=2*counts[1],second_set_checks=2*counts[0],sha=query_digest.hexdigest())
    if verify:assert read("audit.json")==out
    else:write("audit.json",out)
    print(out)

if __name__=="__main__":check("--verify" in sys.argv)
