"""Use only native resolved flags from predeclared paired runs and task-level selectors."""
import argparse
from collections import Counter
from math import ceil
from random import Random
from statistics import mean
from predict import ARMS, EXP, HERE, SOURCES, h, read, records, save

def binary(text):
    normalized=text.strip().lower()
    if normalized in {"true","yes","pass","passed","resolved","1","✅","✓"}:
        return 1
    if normalized in {"false","no","fail","failed","unresolved","0","❌","✗"}:
        return 0
    if normalized in {"n/a","na","none","null","?","—","-","missing",""}:
        return None
    raise ValueError(f"Unknown resolved-field encoding {text!r}")

def project_outcomes():
    metadata=read(HERE/"metadata.json")
    data={}
    for repo in SOURCES:
        sections=records(repo,True)
        allowed=metadata[repo]["rows"]
        rows={}
        for (rep,arm),seq in sections.items():
            assert [{k:a[k] for k in ("id","idx","date")} for a in seq]==allowed
            for a in seq:
                rows.setdefault(a["id"],{}).setdefault(str(rep),{})[arm]=binary(a["verdict"])
        data[repo]=rows
    return data

def stats(pred,observed):
    tasks=[]
    counts=Counter()
    for p in pred:
        runs=observed[p["repo"]][p["id"]]
        assert set(runs)==set(map(str,p["replicates"]))
        complete=[]
        for ix,pair in runs.items():
            assert set(pair)=={"ON","OFF"}
            counts["published_pairs"]+=1
            if None in pair.values():
                counts["incomplete_pairs"]+=1
                continue
            complete.append(pair)
            counts["both_"+str(pair["ON"]) if pair["ON"]==pair["OFF"] else ("on_only" if pair["ON"] else "off_only")]+=1
        if not complete:
            continue
        outcomes={m:[r["ON" if p["arms"][m] else "OFF"] for r in complete] for m in ARMS}
        tasks.append(dict(id=p["id"],repo=p["repo"],on=p["arms"],outcomes=outcomes,n=len(complete)))
    scopes={"all":tasks}|{repo:[r for r in tasks if r["repo"]==repo] for repo in SOURCES}
    report={}
    for scope,rows in scopes.items():
        arms={}
        for mode in ARMS:
            values=[mean(r["outcomes"][mode]) for r in rows]
            outcomes=[v for r in rows for v in r["outcomes"][mode]]
            arms[mode]=dict(tasks=len(rows),on_tasks=sum(r["on"][mode] for r in rows),task_mean=mean(values),
                            pair_hits=sum(outcomes),pairs=len(outcomes))
        contrasts={}
        project_ids=sorted({r["repo"] for r in rows})
        blocks=[[i for i,r in enumerate(rows) if r["repo"]==repo] for repo in project_ids]
        for other in ("Hash","Strength","Late","AlwaysON","AlwaysOFF","LastDonor","Lag2"):
            diff=[mean(r["outcomes"]["Link"])-mean(r["outcomes"][other]) for r in rows]
            rng=Random(810711)
            samples=sorted(sum(sum(diff[i] for i in rng.choices(block,k=len(block))) for block in blocks)/len(rows) for _ in range(10000))
            contrasts["Link-"+other]=dict(delta=mean(diff),ci=[samples[ceil(len(samples)*q)-1] for q in (.025,.975)],
                wins=sum(d>0 for d in diff),losses=sum(d<0 for d in diff),ties=diff.count(0),
                different_choice=sum(r["on"]["Link"]!=r["on"][other] for r in rows))
        bounds={}
        for name,op in (("lower",min),("upper",max)):
            bounds[name]=mean(op(mean(r["outcomes"]["AlwaysON"]),mean(r["outcomes"]["AlwaysOFF"])) for r in rows)
        report[scope]=dict(arms=arms,contrasts=contrasts,task_oracle=bounds)
    return tasks,dict(scopes=report,pairs=counts)

def run(verify,fetch):
    for f,pin in read(HERE/"seal.json").items():
        assert h((EXP/f).read_bytes())==pin,f
    if fetch or not verify:
        save("observed.json.gz",project_outcomes(),verify)
    tasks,report=stats(read(HERE/"predictions.json.gz"),read(HERE/"observed.json.gz"))
    save("scores.json.gz",tasks,verify)
    save("results.json",report,verify)
    print("Link minus Hash",report["scopes"]["all"]["contrasts"]["Link-Hash"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--upstream",action="store_true",help="also recheck outcomes against pinned author files")
    a=cli.parse_args()
    run(a.verify,a.upstream)
