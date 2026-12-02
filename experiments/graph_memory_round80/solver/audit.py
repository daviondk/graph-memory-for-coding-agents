"""Reparse each raw native log and count distinct edits, issue checks, decisions and inference."""
from collections import Counter
from common import HERE, R79, h, load, save
from importlib.util import module_from_spec,spec_from_file_location

def audit(prefix, native_parser):
    fetch=lambda name:load(prefix+name)
    calls,traces=fetch("calls.json.gz"),fetch("trajectories.json.gz")
    native,logs=fetch("native-results.json"),fetch("native-logs.json.gz")
    totals=fetch("results.json")
    statuses=Counter()
    rows={}
    for iid,t in traces.items():
        n=native[iid]
        assert set(n["patches"].values())==set(n["runs"])==set(logs[iid])
        f,p=map(set,(n["registered"]["f2p"],n["registered"]["p2p"]))
        assert f and p and not f&p
        parse=native_parser.get_parser(n["parser"])
        for key,run in n["runs"].items():
            raw=logs[iid][key]
            assert h(raw)==run["log_sha"]
            status=parse(raw)
            assert status==run["statuses"] and f|p<=set(status)
            passed={name for name,v in status.items() if v=="PASSED"}
            assert run["resolved"]==(passed==f|p) and run["unexpected"]==len(passed-(f|p))
        statuses.update(a["status"] for a in t["attempts"].values())
        rows[iid] = dict(unique_nonempty=len(set(n["patches"].values())-{h("")}),
            public_ceil=max(sum(v for _,v in outcome["checks"]) for outcome in t["observations"].values()),
            native_ceil=any(run["resolved"] for run in n["runs"].values()),
            distinct_choice_digests={a:len({n["patches"][candidate] for candidate in totals["tasks"][iid]["arms"][a]["choices"]}) for a in totals["arms"]},
            cross_condition_changes={other:sum(n["patches"][pr["arms"]["JOIN"]["candidate"]]!=n["patches"][pr["arms"][other]["candidate"]] for pr in t["predictions"]) for other in ("LOG","BAG")})
    return dict(tasks=rows,statuses=dict(statuses),native_runs=sum(len(x["runs"]) for x in native.values()),
        logical_model_calls=(60 if prefix else 66),physical_model_calls=len(calls),
        input_tokens=sum(c["n_input"] for c in calls.values()),output_tokens=sum(c["n_output"] for c in calls.values()),
        generation_wall_s=round(sum(c["elapsed_s"] for c in calls.values()),3),
        transport_retries=sum(len(c["transport_errors"]) for c in calls.values()))

if __name__=="__main__":
    spec=spec_from_file_location("r79_native_transport",R79/"score.py")
    mod=module_from_spec(spec)
    spec.loader.exec_module(mod)
    parser=mod.official()
    save("audit.json",{name:audit(prefix,parser) for name,prefix in (("primary",""),("anchored","anchor/"))})
