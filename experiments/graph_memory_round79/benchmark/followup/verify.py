"""Rebuild both memory reads and accepted drafts, then rescore committed logs without model inference."""
import gzip
import json
from revise import ARMS,HERE,cards,decode,h,latest_diff,previous,read,retrieval
from score import official

def run():
    assert all(h((HERE/f).read_bytes())==v for f,v in read("decision-seal.json").items())
    assert all(h((HERE.parent/f).read_bytes())==v for f,v in cards.read("decision-seal.json").items())
    source=cards.read("selection.json")["tasks"]
    assert cards.build()["tasks"]==source
    ds=cards.read("decisions.json")
    qs,new,cs,native=map(read,("queries.json","decisions.json","calls.json","native-results.json"))
    ev=official()
    logs=json.loads(gzip.decompress((HERE/"native-logs.json.gz").read_bytes()))
    assert set(qs)==set(new)==set(native)==set(source)==set(logs)
    used=set()
    for iid,row in source.items():
        d=latest_diff(iid,ds)
        q=qs[iid]
        qb,_=previous.prompt(iid,row,"ONE",ds[iid]["ONE"]["quota"])
        assert h(qb+"\n\n"+d)==q["user_sha"] and cs[q["call"]]["text"]==q["query"]
        used.add(q["call"])
        selected=retrieval(iid,row,q["query"])
        n=native[iid]
        assert set(new[iid])==set(ARMS) and n["patches"]["base"]==h("")
        for arm,r in new[iid].items():
            text,shown=previous.prompt(iid,selected,arm,r["quota"])
            assert r["user_sha"]==h(d+"\n\n"+text) and shown==r["visible"] and r["selected"]==selected["selection"][arm]
            assert decode(iid,shown,cs[r["call"]]["text"],ds[iid]["ONE"]["patch"])==(r["patch"],r["status"])
            assert n["patches"][arm]==h(r["patch"])
            used.add(r["call"])
        assert set(n["patches"].values())==set(n["runs"])==set(logs[iid])
        for dh,raw in logs[iid].items():
            score=n["runs"][dh]
            st=ev.get_parser(n["parser"])(raw)
            assert h(raw)==score["log_sha"] and score["statuses"]==st
            f,p=map(set,(n["registered"]["f2p"],n["registered"]["p2p"]))
            assert f and p and not f&p and f|p<=set(st)
            passed={x for x,v in st.items() if v=="PASSED"}
            assert score["resolved"]==(passed==f|p) and score["unexpected"]==len(passed-(f|p))
            assert score["f2p"]==[len(f&passed),len(f)] and score["p2p"]==[len(p&passed),len(p)]
    assert used==set(cs)
    assert all(c["n_input"]==2400 and k==c["token_sha"] and not c["transport_errors"] for k,c in cs.items())
    print("Verified",len(qs),"questions,",len(cs),"physical calls,",sum(map(len,logs.values())),"native runs.")
if __name__=="__main__":
    run()
