"""Post-hoc concentration / project-deletion audit of the published per-task ledger."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
HYBRID=HERE.parent
TRANSFER=HYBRID.parent/"transfer"
CONTROLS=("InternPool","PlusBoth")
TREAT="HybridLRU"


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def require(ok, label):
    if not ok:
        raise ValueError(label)


def paired(records,control):
    by_project=defaultdict(list)
    for r in records:
        if r["reads"]:
            m=r["methods"]
            difference=m[TREAT]["exchange"]-m[control]["exchange"]
            by_project[r["project"]].append((difference,Fraction(difference,r["reads"])))
    rates={k:sum(r for _,r in vs) for k,vs in by_project.items()}
    raw={k:-sum(d for d,_ in vs) for k,vs in by_project.items()}
    nt=sum(map(len,by_project.values()))
    total=sum(rates.values())
    loo={k:(total-rates[k])/(nt-len(by_project[k])) for k in by_project}
    # Independent direct recomputation: remove the whole project before taking the task mean.
    for k,value in loo.items():
        remain=[r for p,records in by_project.items() if p!=k for _,r in records]
        require(value==sum(remain)/len(remain),"project deletion")
    saved=sum(raw.values())
    order=sorted(raw,key=lambda k:(-raw[k],k))
    require(len(order)>=2 and saved>0,"two active projects and a positive net saving")
    low,high=min(loo.values()),max(loo.values())
    sign=lambda x: int(x>0)-int(x<0)
    return dict(paired_mean=float(total/nt),projects=len(rates),tasks=nt,
                project_wins=sum(v<0 for v in rates.values()),project_ties=sum(v==0 for v in rates.values()),
                project_losses=sum(v>0 for v in rates.values()),
                project_sign_disagreements_raw_vs_macro=sum(sign(raw[k])!=-sign(rates[k]) for k in rates),
                wins=sorted(k for k in rates if rates[k]<0),
                leave_one_out=dict(minimum=float(low),maximum=float(high),
                                   min_projects=sorted(k for k in loo if loo[k]==low),
                                   max_projects=sorted(k for k in loo if loo[k]==high)),
                net_bytes_saved=saved, greatest_contributors=[
                    dict(project=k,raw_saved=raw[k],share=raw[k]/saved) for k in order[:2]],
                top_two_share=sum(raw[k] for k in order[:2])/saved)


def verify_inputs():
    catalog=load(HYBRID/"catalog.json.gz")["selected"]
    old=load(TRANSFER/"catalog.json.gz")
    july={name.lower().rstrip("/") for name,_ in old["july_pairs"]}
    def project_id(name):
        return hashlib.sha256(("swe-rebench-r71/project/"+name).encode()).hexdigest()[:20]
    legacy=load(TRANSFER.parent.parent/"graph_memory_round84/actions/roster.json.gz")
    require({(project_id(name),task) for name,task in old["july_pairs"]}==
            {(v["project"],v["task"]) for v in legacy.values()},"old-complete salted pair mapping")
    development=old["selected"]
    require(not(set(catalog)&set(development)),"disjoint spring trajectory IDs")
    all_new_tasks={r["task"] for r in catalog.values()}
    all_new_projects={r["project"] for r in catalog.values()}
    require(all_new_tasks=={r["task"] for r in development.values()} and
            all_new_projects=={r["project"] for r in development.values()},"shared spring panels")
    for r in catalog.values():
        name=r["repo"].lower().rstrip("/")
        pid=project_id(name)
        require(r["project"]==pid and r["prior_project"]==(name in july),"independent project classification")
    return catalog,dict(whole_july_names=len(july),new_session_ids_vs_spring01=len(catalog),
                        shared_spring01_tasks=len(all_new_tasks),shared_spring01_projects=len(all_new_projects))


def audit():
    journal=load(HYBRID/"task_metrics.json.gz")
    original=load(HYBRID/"results.json.gz")
    projection=load(HYBRID/"ledger.json.gz")
    bank=load(HYBRID/"inputs.json.gz")
    catalog,overlap=verify_inputs()
    panels={}
    panel_ids={}
    for run in (2,3):
        label=f"Spring{run}"
        ids=[sid for sid,v in catalog.items() if v["run"]==run and not v["prior_project"] and sid in bank]
        entries=[journal[label+"/"+sid] for sid in ids]
        active=[r for r in entries if r["reads"]]
        active_projects={r["project"] for r in active}
        panel_ids[label]=(active_projects,{r["task"] for r in active})
        signatures=set()
        demand=Counter()
        for sid,r in zip(ids,entries):
            require(r["project"]==catalog[sid]["project"] and r["task"]==catalog[sid]["task"] and
                    r["new"] and (r["project"],r["task"]) not in signatures,"duplicate or mislabeled task")
            signatures.add((r["project"],r["task"]))
            calls=[step for _,lines in bank[sid] for step,_ in lines]
            require(len(calls)==len(set(calls))==r["reads"] and calls==sorted(calls),"projection order/count")
            c=Counter(projection[sid]["counts"])
            require(c["eligible_reads"]==r["reads"] and c["read_accepted"]==r["reads"]+c["before_first"],
                    "prefix denominator")
            demand.update(c)
            for name in (TREAT,*CONTROLS):
                m=Counter(r["methods"][name])
                require(m["exchange"]==16*m["sql"]+8*m["rows"]+m["blob"],"exact charge")
        stat=original[label+"/new"]
        require(len(active)==stat["tasks"] and len(active_projects)==stat["projects"],"active roster")
        controls={control:paired(entries,control) for control in CONTROLS}
        for name,value in controls.items():
            ref=stat["contrasts"][TREAT+"-"+name]
            require(abs(ref["mean"]-value["paired_mean"])<1e-12 and value["net_bytes_saved"]==
                    stat["costs"][name]["exchange"]-stat["costs"][TREAT]["exchange"],"published aggregate")
        stores={scheme:dict(sum((Counter(r["storage"][scheme]) for r in entries),Counter()))
                for scheme in ("Fused","PlusByte")}
        require(stores==stat["storage"],"server footprints")
        gains=[set(v["wins"]) for v in controls.values()]
        panels[label]=dict(sessions=len(entries),projects_with_writes_or_reads=len({r["project"] for r in entries}),
            active_tasks=len(active),active_projects=len(active_projects),reads=demand["eligible_reads"],
            excluded_before_first=demand["before_first"],read_starts=demand["read_starts"],read_blocks=demand["read_blocks"],
            controls=controls,winning_either=len(set.union(*gains)),winning_both=len(set.intersection(*gains)),
            storage=stores)
    wins={c:{p:set(panels[p]["controls"][c]["wins"]) for p in panels} for c in CONTROLS}
    both_active=panel_ids["Spring2"][0]&panel_ids["Spring3"][0]
    overlap["projects_active_in_both_runs"]=len(both_active)
    overlap["tasks_active_in_both_runs"]=len(panel_ids["Spring2"][1]&panel_ids["Spring3"][1])
    overlap["gain_projects_by_control"]={c:dict(either_run=len(s["Spring2"]|s["Spring3"]),
                                                both_runs=len(s["Spring2"]&s["Spring3"]),
                                                ever_winning_and_active_in_both=len((s["Spring2"]|s["Spring3"])&both_active))
                                        for c,s in wins.items()}
    return dict(method="post-hoc project deletion and signed net byte concentration",overlap=overlap,panels=panels,
                input_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in
                              (HYBRID/"task_metrics.json.gz",HYBRID/"results.json.gz",HYBRID/"inputs.json.gz",
                               HYBRID/"ledger.json.gz",HYBRID/"catalog.json.gz")})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect",action="store_true",help="write only if the result file is absent")
    args=cli.parse_args()
    value=audit()
    path=HERE/"results.json"
    if args.collect:
        with path.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(value,f,sort_keys=True,indent=2)
            f.write("\n")
    else:
        require(json.loads(path.read_bytes())==value,"stored diagnostics")
    for panel,r in value["panels"].items():
        for name,v in r["controls"].items():
            print(panel,name,v["project_wins"],v["project_ties"],v["project_losses"],
                  v["leave_one_out"]["minimum"],v["leave_one_out"]["maximum"],v["greatest_contributors"],v["top_two_share"])
