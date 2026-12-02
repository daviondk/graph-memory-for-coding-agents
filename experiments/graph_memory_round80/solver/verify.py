"""Check sealed source edits, action links, blinded choices and native totals offline."""
from importlib.util import module_from_spec, spec_from_file_location
from itertools import permutations
from common import HERE, TASKS, h, inventory, load

def local_module(name):
    spec=spec_from_file_location("r80_"+name,HERE/(name+".py"))
    mod=module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def run():
    gen=local_module("generate")
    grade=local_module("grade")
    seal=load("prediction-seal.json")
    assert all(h((HERE/k).read_bytes())==v for k,v in seal.items())
    traces,calls=load("trajectories.json.gz"),load("calls.json.gz")
    assert set(traces)==set(TASKS)
    referenced=set()
    for key,c in calls.items():
        assert c["token_sha"]==key and not c["transport_errors"]
        assert c["n_input"]==c["budget"] and c["n_output"]<=c["limit"] and c["unpadded"]<=c["budget"]
    for iid,row in traces.items():
        sources,hashes,defs=inventory(iid)
        assert hashes==row["modules"] and h(row["issue"])==row["issue_sha"]
        assert row["observations"]["base"]==load("open-base.json.gz")[iid]
        patches={"base":""}
        for name,r in row["attempts"].items():
            referenced.update([r["locate"],r["edit"]])
            assert gen.decode(sources,r["shown"],calls[r["edit"]]["text"])==(r["patch"],r["status"])
            patches[name]=r["patch"]
        for name,obs in row["observations"].items():
            assert obs["patch_sha"]==h(patches[name])
            assert len(obs["checks"])==2 and all(type(v) is bool for _,v in obs["checks"])
        assert {tuple(p["order"]) for p in row["predictions"]}==set(permutations(gen.NAMES))
        for pred in row["predictions"]:
            order=pred["order"]
            for arm,out in pred["arms"].items():
                referenced.add(out["call"])
                c=calls[out["call"]]
                assert c["user"]==gen.read_text(iid,row["issue"],order,patches,row["observations"],arm,pred["quota"])
                assert out["candidate"]==order["ABC".index(c["text"])]
            expected=max(order,key=lambda n:sum(v for _,v in row["observations"][n]["checks"]))
            assert pred["mechanical"]==expected
    assert referenced==set(calls)
    if (HERE/"native-results.json").exists():
        native,logs=load("native-results.json"),load("native-logs.json.gz")
        for iid,row in native.items():
            for name,digest in row["patches"].items():
                diff="" if name=="base" else traces[iid]["attempts"][name]["patch"]
                assert h(diff)==digest
            for key,run in row["runs"].items():
                assert h(logs[iid][key])==run["log_sha"]
                for set_name in ("f2p","p2p"):
                    registered=row["registered"][set_name]
                    assert len(registered)==run[set_name][1]
                    assert set(registered)<=set(run["statuses"])
                    assert sum(run["statuses"][test]=="PASSED" for test in registered)==run[set_name][0]
        assert load("results.json")==grade.compute(traces,native)
    print(len(traces),"tasks,",len(calls),"recorded calls; archived decisions verified")

if __name__=="__main__":
    run()
