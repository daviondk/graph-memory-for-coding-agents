"""Exhaustive source-rank replay and demonstration-interface check for the example."""
from collections import Counter, defaultdict
from fractions import Fraction
from http.server import ThreadingHTTPServer
import json
import sys
import tempfile
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen
from scope import HERE, R73, describe, exhaustive, key, policies, windows

sys.path.insert(0,str(R73/"service"))
from app import handler
from database import create


def oracle(events,mask):
    scores=defaultdict(Fraction);tags={}
    for j,(d,ids) in enumerate(events):
        if mask & (1<<j):
            for idx,file in enumerate(ids):
                scores[file]+=Fraction(1,d);tags[file]=(j,-idx)
    return [(f,str(scores[f])) for f in sorted(scores,key=lambda f:(scores[f],tags[f]),reverse=True)]


def all_windows():
    counts=Counter()
    for w in windows():
        for mode,mandatory,groups in policies(w):
            first=describe(w["events"],mandatory,groups)
            direct=exhaustive(w["events"],mandatory,groups)
            assert direct==first,key(w,mode)
            counts.update(policy_windows=1,worlds=1<<len(groups),files=len(direct))
            for current,possible,own,strong,has_own in direct.values():
                if not current and possible:
                    counts["changing"]+=1
                    counts["own_misses"]+=not own
                    counts["strong_misses"]+=not strong
    expected=json.loads((HERE/"results.json").read_bytes())["counts"]["all"]
    for left,right in (("changing","changeable"),("policy_windows","window_policy"),("files","files"),
                       ("worlds","worlds"),("own_misses","own_misses"),("strong_misses","strong_misses")):
        assert counts[left]==expected[right]
    return counts


def interaction():
    selected=json.loads((HERE/"results.json").read_bytes())["example"]
    run,mode,session,stop=selected["visit"];p=selected["target"]
    w=next(w for w in windows() if (w["run"],w["session"],w["stop"])==(run,session,stop))
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        from pathlib import Path
        database=Path(tmp)/"demo.sqlite"
        create(database)
        class Silent(handler(database)):
            def log_request(self,*args,**kwargs):pass
        with ThreadingHTTPServer(("127.0.0.1",0),Silent) as server:
            worker=Thread(target=server.serve_forever,daemon=True);worker.start()
            addr=f"http://127.0.0.1:{server.server_port}"
            def get(endpoint,**args):
                with urlopen(addr+endpoint+"?"+urlencode(args),timeout=10) as res:
                    assert res.status==200
                    return json.loads(res.read())
            try:
                cat=get("/api/catalog")
                sid=next(s["id"] for s in cat["sessions"] if s["run"]==run and s["token"]==session)
                base=dict(sid=sid,stop=stop,mode=mode)
                view=get("/api/window",**base)
                names=view["names"]
                frames={}
                for mask in [7,6,5,4]:
                    result=get("/api/query",**base,file=p,mask=mask)
                    predicted=oracle(w["events"],mask)
                    assert predicted==[(int(z["file"]),z["score"]) for z in result["ranking"]]
                    assert predicted[result["rank"]-1][0]==p
                    frames[str(mask)]=dict(target_rank=result["rank"],ranking=[[names[str(f)],s] for f,s in predicted])
                assert {m:v["target_rank"] for m,v in frames.items()}=={"7":8,"6":6,"5":4,"4":2}
                fixed,g1,g2=view["masks"]
                assert [fixed,g1,g2]==[4,1,2] and set(w["events"][1][1]).isdisjoint({p,1,2})
                rank_of=lambda mask,label:next(i for i,row in enumerate(frames[str(mask)]["ranking"],1) if row[0]==label)
                other=names["3"]
                indirect={str(mask):rank_of(mask,other) for mask in [7,6,5,4]}
                return dict(session_token=session,run=run,task=w["task"],stop=stop,mode=mode,sid=sid,
                            target_raw=p,target_alias=names[str(p)],source_events=[
                                dict(label="E"+str(i),width=d,files=[names[str(f)] for f in files]) 
                                for i,(d,files) in enumerate(w["events"],1)],
                            source_mask_semantics="set bit i retains event i+1",pinned=["E3"],
                            group_incidence={"target":[],"current_top_two":["E1"],"indirect":["E2"]},
                            frames=frames,minimum_withdrawals=2,indirect_competitor=other,indirect_ranks=indirect,
                            replay_path="/api/query?"+urlencode(dict(base,file=p,mask=4)),
                            exact_http_rankings_validated=4)
            finally:
                server.shutdown();worker.join()


def run():
    for name,obj in [("audit.json",all_windows()),("example.json",interaction())]:
        data=(json.dumps(obj,sort_keys=True,indent=2)+"\n").encode()
        if "--verify" in sys.argv:assert (HERE/name).read_bytes()==data
        else:(HERE/name).write_bytes(data)
        print(name,obj if name=="audit.json" else obj["target_alias"])


if __name__=="__main__":run()
