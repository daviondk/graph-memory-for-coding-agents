from itertools import permutations
import gzip
import json
from anchors import HERE, decode, h, inventory, load, primary
from grade_anchor import grade

def verify():
    assert all(h((HERE/f).read_bytes())==v for f,v in load("prediction-seal.json").items())
    traces,calls=load("trajectories.json.gz"),load("calls.json.gz")
    if (HERE/"resume-checkpoint.json").exists():
        checkpoint=load("resume-checkpoint.json")
        for filename,indices,data in (("calls.json.gz",checkpoint["calls"],calls),
                ("trajectories.json.gz",checkpoint["completed"],traces)):
            payload=(json.dumps({k:data[k] for k in indices},ensure_ascii=True,sort_keys=True)+"\n").encode()
            assert h(gzip.compress(payload,mtime=0))==checkpoint["original_archive_sha256"][filename]
    parents=primary.load("trajectories.json.gz")
    referenced=set()
    for iid,row in traces.items():
        sources,hashes,defs=inventory(iid)
        assert row["modules"]==hashes and row["observations"]["base"]==parents[iid]["observations"]["base"]
        patches={"base":""}
        for name,attempt in row["attempts"].items():
            c=calls[attempt["edit"]]
            referenced.add(attempt["edit"])
            assert c["n_input"]==2400 and c["n_output"]<=640 and not c["transport_errors"]
            assert decode(sources,defs,attempt["shown"],c["text"])==(attempt["patch"],attempt["status"])
            assert attempt["selected"]==parents[iid]["attempts"][name]["selected"]
            patches[name]=attempt["patch"]
        assert {k:h(v) for k,v in patches.items()}=={k:v["patch_sha"] for k,v in row["observations"].items()}
        assert {tuple(p["order"]) for p in row["predictions"]}==set(permutations(primary.NAMES))
        for pred in row["predictions"]:
            order=pred["order"]
            for arm,out in pred["arms"].items():
                c=calls[out["call"]]
                referenced.add(out["call"])
                assert c["n_input"]==2400 and c["n_output"]<=4 and c["token_sha"]==out["call"]
                assert c["user"]==primary.read_text(iid,row["issue"],order,patches,row["observations"],arm,pred["quota"])
                assert out["candidate"]==order["ABC".index(c["text"])]
            assert pred["mechanical"]==max(order,key=lambda n:sum(v for _,v in row["observations"][n]["checks"]))
    assert set(calls)==referenced
    if (HERE/"native-results.json").exists():
        native,logs=load("native-results.json"),load("native-logs.json.gz")
        for iid,row in native.items():
            for name,key in row["patches"].items():
                assert key==h("" if name=="base" else traces[iid]["attempts"][name]["patch"])
            for key,run in row["runs"].items():
                assert h(logs[iid][key])==run["log_sha"]
                for field in ("f2p","p2p"):
                    tests=row["registered"][field]
                    assert set(tests)<=set(run["statuses"])
                    assert [sum(run["statuses"][t]=="PASSED" for t in tests),len(tests)]==run[field]
        assert load("results.json")==grade.compute(traces,native)
    print(len(traces),"tasks,",len(calls),"recorded calls; anchored edits and choices verified")

if __name__=="__main__":
    verify()
