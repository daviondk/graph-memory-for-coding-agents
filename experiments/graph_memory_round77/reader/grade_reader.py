"""Score sealed fourth-file choices. The two-stage reader shared its first call across ACTIVE and BLANK."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import random
import statistics
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"deploc"))
from replay import digest, lexical, load as edge_rows, pack

POLICIES = ("ACTIVE","BLANK","DIRECT","BASE4","LEXICAL","ORACLE","ORACLE_BASE_LENGTH","ORACLE_ABSTAIN")
BOOT_SEED = 77143


def read(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))


def call_cost(refs, records):
    unique = list(dict.fromkeys(refs))
    def total(ids):
        selected = [records[k] for k in ids]
        return {"calls":len(ids), "input_tokens":sum(r["n_input"] for r in selected),
                "output_tokens":sum(r["n_output"] for r in selected),
                "elapsed_s":round(sum(r["elapsed_s"] or 0. for r in selected),6),
                "no_timing":sum(r["elapsed_s"] is None for r in selected),
                "reported_transport_errors":sum(len(r.get("transport_errors",[])) for r in selected)}
    return {"logical_all_references":total(refs), "unique_calls_for_policy":total(unique)}


def tally(records):
    rows = []
    for run in (1,2,3):
        part = [(p,n,g) for r,p,n,g in records if r==run]
        tp = sum(p for p,_,_ in part)
        np = sum(n for _,n,_ in part)
        ng = sum(g for _,_,g in part)
        rows.append({"n":len(part), "TP":tp, "FP":np-tp, "FN":ng-tp,
                     "P":tp/np if np else 0., "R":tp/ng if ng else 0.,
                     "F1":2*tp/(np+ng) if np+ng else 0., "all_gold":sum(p==g for p,_,g in part)})
    return {"by_run":rows,"mean_micro_f1":statistics.mean(r["F1"] for r in rows),
            "mean_micro_precision":statistics.mean(r["P"] for r in rows),
            "mean_micro_recall":statistics.mean(r["R"] for r in rows),
            "macro_f1":statistics.mean(2*p/(n+g) for _,p,n,g in records),
            "macro_recall":statistics.mean(p/g for _,p,n,g in records),
            "slots":sum(n for _,_,n,_ in records)}


def estimate(rows, layout):
    by_key = defaultdict(dict)
    for row in rows:
        rec = row["layouts"][layout]
        g = row["ngold"]
        by_key[(row["repo"],row["id"])][row["run"]] = (
            rec["ACTIVE"]["tp"]*2, rec["ACTIVE"]["n"]+g,
            rec["BLANK"]["tp"]*2, rec["BLANK"]["n"]+g)
    groups = defaultdict(list)
    for (repo,_), runs in by_key.items():
        assert sorted(runs)==[1,2,3]
        groups[repo].append([runs[i] for i in (1,2,3)])
    rng = random.Random(BOOT_SEED)
    distribution=[]
    for _ in range(10_000):
        sample = [g for group in groups.values() for g in rng.choices(group,k=len(group))]
        sums=[[0,0,0,0] for _ in range(3)]
        for record in sample:
            for run,values in enumerate(record):
                z=sums[run]
                for i,v in enumerate(values):
                    z[i]+=v
        distribution.append(sum(a/b-c/d for a,b,c,d in sums)/3)
    distribution.sort()
    return [distribution[249],distribution[9749]]


def changes(rows, layout, alternative, control):
    c = Counter()
    win_ids, loss_ids = set(), set()
    for r in rows:
        a,b = (r["layouts"][layout][m] for m in (alternative,control))
        c["changed_choice"] += a["choice"] != b["choice"]
        c["gained"] += a["tp"]>b["tp"]
        c["lost"] += a["tp"]<b["tp"]
        c["tied"] += a["tp"]==b["tp"]
        c["changed_but_tied"] += a["choice"] != b["choice"] and a["tp"]==b["tp"]
        if a["tp"]>b["tp"]:
            win_ids.add(r["id"])
        if a["tp"]<b["tp"]:
            loss_ids.add(r["id"])
    return dict(c, unique_gain_tasks=len(win_ids), unique_loss_tasks=len(loss_ids))


def grade(verify):
    data = read("inputs.json.gz")
    decisions = read("decisions.json.gz")
    calls = read("calls.json.gz")
    labels = {r["id"]:set(r["gold"]) for r in edge_rows("labels.jsonl.gz")}
    assert set(decisions)=={r["id"]+"/"+str(r["run"]) for r in data}
    all_rows = []
    accounting = defaultdict(lambda:defaultdict(list))
    counters = defaultdict(Counter)
    for r in data:
        k, run = r["id"],r["run"]
        key=k+"/"+str(run)
        gold=labels[k]
        menu=list(dict.fromkeys(p for p in (r["original4"],r["from_a"],r["from_c"]) if p))
        base=r["base"]
        terms=set(r["terms"])
        lex=max(menu,key=lambda p:lexical(p,terms)) if menu else None
        oracle=next((p for p in menu if p in gold), menu[0] if menu else None)
        out={"id":k,"run":run,"repo":r["repo"],"eligible":bool(gold),"ngold":len(gold),
             "menu_size":len(menu),"base_n":len(base),"base_tp":len(set(base)&gold),"layouts":{}}
        for layout,pkt in decisions[key].items():
            v=pkt["calls"]
            source = pkt["read"]
            assert source is None or r["cards"][source]
            can_read = len(menu)>=2 and any(r["cards"].values())
            choices={"ACTIVE":pkt["active"],"BLANK":pkt["blank"],"DIRECT":pkt["direct"],
                     "BASE4":r["original4"],"LEXICAL":lex,"ORACLE":oracle,
                     # Descriptive upper bounds added after the confirmatory comparison.
                     "ORACLE_BASE_LENGTH":oracle if r["original4"] is not None else None,
                     "ORACLE_ABSTAIN":oracle if oracle in gold else None}
            cc=counters[layout]
            cc["rows"]+=1
            cc["callable_menus"]+=len(menu)>=2
            cc["read_available"]+=int(can_read)
            cc["requested"]+=source is not None
            cc["available_card_offers"]+=sum(bool(c) for c in r["cards"].values()) if can_read else 0
            if source:
                cc["read_"+source]+=1
                assert calls[v["active"]]["n_input"]==calls[v["blank"]]["n_input"]
                assert calls[v["active"]]["grammar"]==calls[v["blank"]]["grammar"]
            elif choices["ACTIVE"]!=choices["BLANK"]:
                raise ValueError("Shared direct choice diverged")
            for m,last in (("ACTIVE","active"),("BLANK","blank"),("DIRECT","direct")):
                references = []
                if len(menu)>=2:
                    references = [v["direct"]] if m=="DIRECT" else [v["choice"]] + ([v[last]] if source else [])
                accounting[layout][m].extend(references)
            scores={}
            for m,p in choices.items():
                assert p is None or p in menu
                files=set(base)
                if p: files.add(p)
                scores[m]={"choice":p,"tp":len(files&gold),"n":len(files)}
            out["layouts"][layout]=dict(scores,read=source,read_available=can_read)
        all_rows.append(out)
    assert len(all_rows)==len(data) and set(k for vv in accounting.values() for aa in vv.values() for k in aa)==set(calls)
    rows=[r for r in all_rows if r["eligible"]]
    result={"eligible_tasks":len({r["id"] for r in rows}),"eligible_task_runs":len(rows),
            "input_task_runs":len(all_rows),"bootstrap_seed":BOOT_SEED,"layouts":{},
            "actual_experiment_cost":call_cost(list(calls),calls)["unique_calls_for_policy"],
            "files_sha256":{n:digest((HERE/n).read_bytes()) for n in ("inputs.json.gz","decisions.json.gz","calls.json.gz")}}
    original_micro = None
    if not verify:
        from score_edges import official
        original_micro = official()
    for layout in ("A","B"):
        summaries={}
        for m in POLICIES:
            scores=[(r["run"],r["layouts"][layout][m]["tp"],r["layouts"][layout][m]["n"],r["ngold"]) for r in rows]
            sums=tally(scores)
            sums["hits_from_extra_slot"]=sum(r["layouts"][layout][m]["tp"]-r["base_tp"] for r in rows)
            sums["extra_slots_used"]=sum(r["layouts"][layout][m]["n"]-r["base_n"] for r in rows)
            if original_micro is not None:
                for run,by in enumerate(sums["by_run"],1):
                    files = {}
                    for a,b in zip(data,all_rows,strict=True):
                        if a["run"]==run:
                            chosen=b["layouts"][layout][m]["choice"]
                            files[a["id"]]=a["base"]+([chosen] if chosen else [])
                    author = original_micro(files,labels)
                    assert all(abs(author[field]-v)<1e-12 for field,v in by.items()), (layout,m,run)
            sums["cost_on_all_inputs"] = call_cost(accounting[layout][m],calls)
            summaries[m]=sums
        active=summaries["ACTIVE"]["mean_micro_f1"]
        primary=active-summaries["BLANK"]["mean_micro_f1"]
        eligible_sources=[r["layouts"][layout]["read"] for r in rows]
        result["layouts"][layout]={
            "metrics":summaries,"all_input_reads":dict(counters[layout]),
            "eligible_read_requests":sum(s is not None for s in eligible_sources),
            "eligible_read_available":sum(r["layouts"][layout]["read_available"] for r in rows),
            "eligible_unique_cases_with_reads":len({r["id"] for r in rows if r["layouts"][layout]["read"]}),
            "eligible_unique_cases_with_changed_choices":len({r["id"] for r in rows if
                r["layouts"][layout]["ACTIVE"]["choice"]!=r["layouts"][layout]["BLANK"]["choice"]}),
            "paired_active_minus_blank":dict(changes(rows,layout,"ACTIVE","BLANK"),
                                             mean_micro_f1_delta=primary,bootstrap_95=estimate(rows,layout)),
            "paired_active_minus_direct":changes(rows,layout,"ACTIVE","DIRECT"),
            "paired_active_minus_base4":changes(rows,layout,"ACTIVE","BASE4"),
            "paired_oracle_minus_base4":changes(rows,layout,"ORACLE","BASE4"),
            "per_project_delta":{repo:tally([(r["run"],r["layouts"][layout]["ACTIVE"]["tp"],
                                    r["layouts"][layout]["ACTIVE"]["n"],r["ngold"]) for r in rows if r["repo"]==repo])["mean_micro_f1"]
                              -tally([(r["run"],r["layouts"][layout]["BLANK"]["tp"],
                                    r["layouts"][layout]["BLANK"]["n"],r["ngold"]) for r in rows if r["repo"]==repo])["mean_micro_f1"]
                              for repo in sorted({r["repo"] for r in rows})}}
    result["layout_disagreement_on_eligible_rows"]={m:sum(r["layouts"]["A"][m]["choice"]!=r["layouts"]["B"][m]["choice"]
                                                            for r in rows) for m in POLICIES}
    raw=pack(all_rows)
    result["paired_sha256"]=digest(raw)
    report=json.dumps(result,indent=2,sort_keys=True)+"\n"
    if verify:
        assert gzip.decompress((HERE/"paired.jsonl.gz").read_bytes())==raw
        assert (HERE/"results.json").read_text()==report
        print("Verified sealed choices, costs, metrics, and paired bootstrap offline.")
    else:
        (HERE/"paired.jsonl.gz").write_bytes(gzip.compress(raw,mtime=0))
        (HERE/"results.json").write_text(report)
        print({layout:v["paired_active_minus_blank"] for layout,v in result["layouts"].items()})


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--verify",action="store_true")
    grade(p.parse_args().verify)
