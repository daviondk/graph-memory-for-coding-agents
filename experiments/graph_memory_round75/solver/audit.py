"""Independent resource, decision, alias and test-status checks over the frozen receipts."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import re
from inputs import HERE,ARMS,read,save,h

def main():
    native=read("native-results.json");dec=read("decisions.json");fmt=read("format-decisions.json")
    calls=read("calls.json");meta=read("inputs.json")
    logs=json.loads(gzip.decompress((HERE/"native-logs.json.gz").read_bytes()))
    result={};nst=0
    for task,arms in dec.items():
        report=native[task]
        rows={}
        for arm,d in arms.items():
            first,mid,end=[calls[d[k]] for k in ("first","method_call","edit_call")]
            menu=meta["tasks"][task]["menu"][arm]
            assert menu[int(first["text"])-1]==d["file"]
            assert mid["n_input"]==2048 and end["n_input"]==2600
            assert (first["n_output"]<=4 and mid["n_output"]<=30 and end["n_output"]<=400)
            assert all(len(c["transport_errors"])==0 for c in (first,mid,end))
            keys=report["patches"];seen=len(set(d["visible"]))
            assert len(d["visible"])==seen and all(isinstance(z,int) for z in d["visible"])
            for name,src in ((arm,d),("format_"+arm,fmt[task][arm])):
                assert h(src["patch"])==keys[name]
            rows[arm]=dict(file=d["file"],symbols=len(d["methods"]),visible=seen,
                 source_is_gold=d["file"] in report["official_old_paths"],
                 input_tokens=[c["n_input"] for c in (first,mid,end)],output_tokens=[c["n_output"] for c in (first,mid,end)],
                 strict=native[task]["runs"][keys[arm]]["resolved"],format=native[task]["runs"][keys["format_"+arm]]["resolved"])
        groups=report["registered"];all_ids=set(groups["f2p"]+groups["p2p"])
        for dh,grade in report["runs"].items():
            text=logs[task][dh];assert h(text)==grade["log_sha"]
            found={}
            for line in text.splitlines():
                m=re.match(r"^(PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)\s+([^ ]+::[^ ]+)",line.strip())
                if m:found[m[2]]=m[1]
                else:
                    m=re.search(r"(\S+\.py::\S+)\s+(PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)\b",line.strip())
                    if m:found[m[1]]=m[2]
            assert all_ids<=found.keys(),(task,len(found),len(all_ids))
            assert all(found[k]==grade["statuses"][k] for k in all_ids)
            assert sum(found[k]=="PASSED" for k in groups["f2p"])==grade["f2p"][0]
            assert sum(found[k]=="PASSED" for k in groups["p2p"])==grade["p2p"][0]
            nst+=len(all_ids)
        result[task]=dict(decisions=rows,different_primary_menu=meta["tasks"][task]["menu"]["bm25"]!=meta["tasks"][task]["menu"]["mixed"],
                          different_primary_file=rows["bm25"]["file"]!=rows["mixed"]["file"])
    return dict(tasks=result,physical_calls=len(calls),logical_calls=sum(len(a)*3 for a in dec.values()),
                physical_input=sum(x["n_input"] for x in calls.values()),physical_output=sum(x["n_output"] for x in calls.values()),
                test_statuses_independently_verified=nst)
if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--verify",action="store_true");args=cli.parse_args()
    res=main()
    if args.verify:assert read("audit.json")==res
    else:save("audit.json",res)
    print(res)
