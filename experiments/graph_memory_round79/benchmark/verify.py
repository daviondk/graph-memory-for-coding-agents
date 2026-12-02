"""Verify the generators, source capsules, raw completions and native outcomes independently of the GPU."""
import gzip
import json
from cards import ARMS, HERE, build, h, read
from generate import BUDGET, make_patch, prompt
from score import official

def verify():
    ev=official()
    assert all(h((HERE/f).read_bytes())==s for f,s in read("decision-seal.json").items())
    assert build()==read("selection.json")
    sel=read("selection.json")["tasks"]
    logs=json.loads(gzip.decompress((HERE/"native-logs.json.gz").read_bytes()))
    results,cs,dec=read("native-results.json"),read("calls.json"),read("decisions.json")
    used=set()
    assert set(sel)==set(logs)==set(results)==set(dec)
    for iid,row in sel.items():
        native=results[iid]
        assert set(native["patches"])=={"base",*ARMS} and set(native["runs"])==set(logs[iid])==set(native["patches"].values())
        for arm,d in dec[iid].items():
            txt,shown=prompt(iid,row,arm,d["quota"])
            assert h(txt)==d["user_sha"] and shown==d["visible"]
            call=cs[d["call"]]
            assert d["call"]==call["token_sha"] and call["n_input"]==BUDGET and not call["transport_errors"]
            used.add(d["call"])
            assert make_patch(iid,shown,call["text"])==(d["patch"],d["status"])
            assert h(d["patch"])==native["patches"][arm]
        assert set(dec[iid])==set(ARMS) and native["patches"]["base"]==h("")
        for dh,raw in logs[iid].items():
            n=native["runs"][dh]
            assert n["log_sha"]==h(raw)
            status=ev.get_parser(native["parser"])(raw)
            assert status==n["statuses"]
            passed={name for name,s in status.items() if s=="PASSED"}
            f,p=map(set,(native["registered"]["f2p"],native["registered"]["p2p"]))
            assert f and p and not f&p and f|p<=set(status)
            assert (passed==f|p)==n["resolved"] and n["unexpected"]==len(passed-(f|p))
            assert n["f2p"]==[len(f&passed),len(f)] and n["p2p"]==[len(p&passed),len(p)]
    assert used==set(cs)
    print("Verified",len(dec),"paired tasks,",len(cs),"physical calls,",sum(map(len,logs.values())),"native runs.")

if __name__=="__main__":
    verify()
