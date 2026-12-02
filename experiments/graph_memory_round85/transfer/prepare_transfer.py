"""Reproduce the two-panel project manifest and anonymized causal source/Read streams."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import sys

import archive85 as archive
from transfer_io import HERE, EXP, R84, anon, hashfile, read, require, save, slug

sys.path.insert(0,str(EXP/"graph_memory_round83/behavior"))
import prepare_behavior as behavior
sys.path.insert(0,str(EXP/"graph_memory_round71/external"))
import extract

SPRING = "python_spring2026"
JULY = "multilingual_2026_07"


def manifest(verify):
    jfiles, sfiles = archive.files(JULY), archive.files(SPRING)
    require(len(jfiles)==9 and len(sfiles)==37,"published file counts")
    jm = archive.catalog(jfiles, ["repo","instance_id"])
    sm = archive.catalog(sfiles, archive.META)
    july = {(r["repo"], r["instance_id"]) for shard in jm for r in shard}
    old = {(r["project"], r["task"]) for r in read(R84/"actions/roster.json.gz").values()}
    # Checking both components rules out a salt or spelling mix-up even in colliding task panels.
    require({(anon("project",repo), anon("task",task)) for repo,task in july}==old,
            "July source/legacy salted roster mismatch")
    require(len(july)==111 and len({p for p,t in old})==65,"old complete roster")
    old_repos = {slug(p) for p,t in july}
    old_tasks = {t.lower() for p,t in july}
    rows = [(i,j,r) for i,shard in enumerate(sm) for j,r in enumerate(shard)
            if r["scaffold"]=="cursor" and r["model"]=="composer-2.5"]
    runs = sorted({r["run_index"] for _,_,r in rows})[:2]
    require(len(runs)==2,"two Cursor runs")
    ledger = {}
    for i,j,r in rows:
        if r["run_index"] not in runs:
            continue
        sid = anon("trace",r["trajectory_id"])
        require(sid not in ledger,"duplicate normalized trace id")
        repo,task = r["repo"],r["instance_id"]
        ledger[sid] = dict(shard=i,row=j,repo=repo,project=anon("project",slug(repo)),
                           task=anon("task",task),run=r["run_index"],
                           prior_project=slug(repo) in old_repos,prior_task=task.lower() in old_tasks)
    require(len({(v["run"],v["task"]) for v in ledger.values()})==len(ledger),"duplicate task/run")
    save("catalog.json.gz",dict(revision=archive.REV, spring=sfiles, july=jfiles,
         july_roster_sha=hashfile(R84/"actions/roster.json.gz"),
         july_pairs=sorted([p,anon("task",t)] for p,t in july),
         spring_dataset_rows=sum(map(len,sm)), july_dataset_rows=sum(map(len,jm)),
         runs=runs,selected=ledger),verify)
    print("Selected", len(ledger), "runs",runs, "old registry",len(july),flush=True)


def extract_one(meta, text, sid):
    obj = json.loads(text)
    require(obj["participant"]["scaffold"]=="cursor" and obj["participant"]["model"]=="composer-2.5"
            and obj["run"]["index"]==meta["run"] and anon("trace",obj["trajectory_id"])==sid
            and anon("task",obj["instance_id"])==meta["task"] and obj["repository"]==meta["repo"],
            "trajectory/outer metadata mismatch")
    user = " ".join(x["content"] for x in obj["prompts"]
                    if x.get("role")=="user" and isinstance(x.get("content"),str)).strip()
    if not user:
        return sid, "missing_task_text", {}, []
    if extract.EXCLUDE.search(user):
        return sid, "excluded_task", {}, []
    ident, rec, searches = behavior.archive.project(obj,str(meta["run"]),
                                   {meta["task"]:anon("project",obj["repository"])})
    require(ident==sid and rec["status"]=="included","R82 task status")
    status, projection = behavior.project(obj,sid,searches)
    if projection is None:
        return sid,status,{},[]
    blocks, targets, counts = projection
    rows = []
    ids = {}
    def wide_id(code):
        if code not in ids:
            ids[code] = int(sha256(f"r84/key/{sid}/{code}".encode()).hexdigest()[:13],16)
        return ids[code]
    before_first = 0
    for cut,starts,receipts in blocks:
        for start in starts:
            code = targets[start][0]
            if code:
                if rows:
                    rows[-1][1].append([start,wide_id(code)])
                else:
                    before_first += 1
        for end,start,payload in sorted(receipts):
            if start==0:
                require(end>=cut and len(set(payload))==len(payload),"native grep")
                rows.append([[wide_id(code) for code in payload],[]])
    require(len(set(ids.values()))==len(ids),"52-bit alias")
    counts["before_first"] = before_first
    counts["eligible_reads"] = sum(len(calls) for _,calls in rows)
    require(counts["before_first"]+counts["eligible_reads"]==counts.get("read_accepted",0),"coverage")
    return sid, status, counts, rows


def prepare(verify):
    cat = read(HERE/"catalog.json.gz")
    selected = cat["selected"]
    jobs = []
    for i,spec in enumerate(cat["spring"]):
        wanted = {v["row"]:sid for sid,v in selected.items() if v["shard"]==i}
        if wanted:
            jobs.append((spec,wanted))
    def shard(job):
        spec,wanted = job
        return [(sha256(s.encode()).hexdigest(), *extract_one(selected[sid],s,sid))
                for sid,s in archive.selected(spec,wanted)]
    data = {}
    trace_digests = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for index, batch in enumerate(pool.map(shard,jobs)):
            for digest,sid,status,counts,rows in batch:
                require(sid not in data,"duplicate projected SID")
                data[sid] = (status,counts,rows)
                trace_digests[sid] = digest
            if (index+1)%5==0:
                print("Projected source shards",index+1,"/",len(jobs),flush=True)
    require(set(data)==set(selected),"missing selected metadata")
    exclude = {selected[sid]["task"] for sid,(status,_,_) in data.items() if status=="excluded_task"}
    bank, ledger = {}, {}
    for sid,(status,counts,rows) in data.items():
        if selected[sid]["task"] in exclude and status!="excluded_task":
            status,counts = "excluded_task_in_other_run",{}
        ledger[sid] = dict(status=status,counts=counts,trajectory_sha256=trace_digests[sid])
        if status=="included":
            bank[sid] = rows
    save("ledger.json.gz",ledger,verify)
    save("inputs.json.gz",bank,verify)
    print("Panel statuses",sorted(Counter(v["status"] for v in ledger.values()).items()))


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage",choices=["catalog","inputs"])
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    (manifest if args.stage=="catalog" else prepare)(args.verify)
