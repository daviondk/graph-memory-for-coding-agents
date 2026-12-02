"""Fetch only each selected repository's pre-issue source metadata and seal candidate rankings."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor,as_completed
from select_tasks import LOCAL,EXT,digest,read,write
from forecast import acquire,project

def main(verify):
    roster=read(LOCAL/"cohort.json.gz")
    p=LOCAL/"snapshots.json.gz"
    if verify or p.exists():
        objects=read(p)
    else:
        objects={}
        with ThreadPoolExecutor(max_workers=4) as executor:
            jobs={executor.submit(acquire,t["repo"],t["base"]):q for q,t in roster.items()}
            for job in as_completed(jobs):
                q=jobs[job];objects[q]=job.result()
                print(q,objects[q]["mode"],len(objects[q]["catalog"]),flush=True)
        write(p,objects)
    assert set(objects)==set(roster)
    ranks={q:project(q,t,objects[q],EXT[t["language"]]) for q,t in roster.items()}
    dst=LOCAL/"ranks.json.gz"
    if verify:
        assert read(dst)==ranks
    else:
        write(dst,ranks)
    inputs=["cohort.json.gz","PROTOCOL_RU.md","roster.json","exposure.json","select_tasks.py","build.py",
            "../history.py","../forecast.py","../cohort.py","snapshots.json.gz","ranks.json.gz"]
    seal={n:digest((LOCAL/n).read_bytes()) for n in inputs}
    if verify:
        assert read(LOCAL/"seal.json")==seal
    else:
        write(LOCAL/"seal.json",seal)
    print("sealed",len(ranks),"with anchors",sum(bool(v["anchor"]) for v in ranks.values()),Counter(v["mode"] for v in ranks.values()))

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
