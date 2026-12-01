"""Check both failed examples using public, normalized doctest output from two isolated runs."""
import argparse
import json
import re
from design import HERE, isolation, read, save
import grade


def diagnose():
    records=read(HERE/"per-task.json.gz")
    selected=read(HERE/"selected.json.gz")
    responses=[json.loads(line) for line in (HERE/"generations.jsonl").read_bytes().splitlines()]
    jobs=[]
    for r in responses:
        q,a=r["q"],r["arm"]
        if records[q][a]["all_pass"]:
            continue
        t=selected[q]["task"]
        code,status=grade.parse_answer(r["content"],t["name"])
        assert status=="ok"
        jobs.append(dict(id=q+"|"+a,repo=t["repo"],name=t["name"],path=t["path"],kind="model",answer=code))
    previous=isolation.WORKER
    source='failure_digest=__import__("hashlib").sha256(output.getvalue().encode()).hexdigest()'
    assert source in previous
    isolation.WORKER=previous.replace(source,'failure_text=output.getvalue()')
    outs=[]
    try:
        for i in range(2):
            by_job=isolation.execute(jobs)
            for x in by_job.values():
                x["failure_text"]=re.sub(r"(?<= at )0x[0-9a-fA-F]+(?=>)", "<address>",x["failure_text"])
            outs.append(by_job)
    finally:
        isolation.WORKER=previous
    assert outs[0]==outs[1]
    return outs[0]


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    outputs=diagnose()
    if args.verify:
        assert read(HERE/"failure-audit.json.gz")==outputs
    else:
        save("failure-audit.json.gz",outputs)
    print("All",len(outputs),"failed responses produced identical normalized doctest failures across two isolated replays.")
