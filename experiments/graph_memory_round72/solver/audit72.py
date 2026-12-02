"""Independent checks for public rankings, held-out denominators and paired conclusions."""
from collections import defaultdict
import math
import random
from util72 import HERE, LOCAL, MODES, digest, read, verify_seal, write


def localize(obs):
    bad=[i for i,row in enumerate(obs) if not row["pass"]];good=[i for i,row in enumerate(obs) if row["pass"]]
    all_lines=sorted({n for i in bad for n in obs[i]["lines"]})
    def och(f,p): return f/math.sqrt(len(bad)*(f+p)) if f else 0
    table={}
    for s in all_lines:
        f=sum(s in obs[i]["lines"] for i in bad);p=sum(s in obs[i]["lines"] for i in good)
        cond=edge=0
        for t in {b for i in bad for a,b in obs[i]["edges"] if a==s}:
            a=sum([s,t] in obs[i]["edges"] for i in bad);b=sum([s,t] in obs[i]["edges"] for i in good)
            edge=max(edge,och(a,b))
            if p:cond=max(cond,(a+.5)/(f+1)-(b+.5)/(p+1))
        table[s]=(och(f,p),edge,cond)
    return dict(plain=[],**{m:sorted(all_lines,key=lambda s:(-table[s][j],-table[s][0],s))[:3] for j,m in enumerate(("line","edge","conditional"))})


def audit(verify=False):
    import struct
    verify_seal("decision-seal.json")
    seal=read("input-seal.json")
    for group in ("public","parents","local"):
        for f,h in seal[group].items():assert h==digest((HERE/f).read_bytes())
    panel=read("panel.json.gz",LOCAL); tokens=read("token-plan.json.gz",LOCAL); obs=read("observations.json.gz")
    rows={r["id"]:r for r in read("per-task.json.gz")};calls=read("calls.json.gz")
    res=read("results.json");assert set(panel)==set(obs)==set(rows)==set(tokens)==set(calls)
    totals={}; contests=defaultdict(list); raw_decisions=0; bounded=[]
    response_line={m:dict(in_own_hints=0,all_numeric=0) for m in MODES}
    changed_set=0; changed_permutation=0; cases_one_failure=0; disagreements=[]
    for q,r in rows.items():
        rank=localize(obs[q]["observations"])
        assert rank==obs[q]["selected"]==panel[q]["selected"]
        changed_set+=set(rank['conditional'])!=set(rank['line'])
        changed_permutation+=rank['conditional']!=rank['line'] and set(rank['conditional'])==set(rank['line'])
        cases_one_failure+=sum(not x['pass'] for x in obs[q]['observations'])==1
        assert digest(panel[q]["source"])==obs[q]["source_sha"]
        index=tokens[q]["assignment"]; lengths=set()
        for name in MODES:
            h=index[name]["call"];t=tokens[q]["prompts"][h]
            assert digest(struct.pack("<"+str(len(t))+"I",*t))==h==calls[q][h]["token_sha"]
            assert len(t)==calls[q][h]["n_input"] and calls[q][h]["n_output"]<=112 and index[name]["hints"]==rank[name]
            answer=calls[q][h]['text'].partition('|')[0]
            if answer.isdigit():
                response_line[name]['all_numeric']+=1
                response_line[name]['in_own_hints']+=int(answer) in rank[name]
            lengths.add(len(t))
        assert len(lengths)==1
        raw_decisions+=len(calls[q]); bounded.extend(c["n_output"] for c in calls[q].values())
        ix={s["index"] for s in r["selected"]};assert len(ix)==len(r["selected"])==min(16,r["eligible"])
        assert all(len(x["private"])==len(ix) and x["success"]==(bool(ix) and set(x["private"])=={"pass"}) for x in r["modes"].values())
        d=int(r["modes"]["conditional"]["success"])-int(r["modes"]["line"]["success"])
        contests[q.split("_")[0]].append(d)
        if d:disagreements.append(dict(id=q,effect=d))
    for m in ("original",*MODES):
        valid=[];rare=[];forbidden=[]
        for r in rows.values():
            v=r["modes"][m]
            new=[x for s,x in zip(r["selected"],v["private"]) if not s["duplicate_public"]]
            valid.append(v["success"]);rare.append(bool(new) and set(new)=={"pass"})
            forbidden.extend(v["private"])
        assert sum(valid)==res["modes"][m]["success"] and forbidden.count("pass")==res["modes"][m]["pass_files"]
        totals[m]=dict(primary=sum(valid),all_novel_official_files=sum(rare))
    rng=random.Random(720317);groups=list(contests.values());draw=[]
    for _ in range(20000):
        sample=rng.choices(groups,k=len(groups));draw.append(sum(map(sum,sample))/sum(map(len,sample)))
    draw.sort()
    extra=read('generated-cases.json.gz')
    all_three={m:sum(r['modes'][m]['union_success'] and set(rows[r['id']]['modes'][m]['public'])=={'pass'} for r in extra) for m in ('original',*MODES)}
    out=dict(confirmed_tasks=len(rows),confirmed_exposures=4*len(rows),confirmed_calls=raw_decisions,loss_of_stop_at_cap=sum(x==112 for x in bounded),rank_tables=len(obs),
             prompt_len_range=[min(len(v) for p in tokens.values() for v in p["prompts"].values()),max(len(v) for p in tokens.values() for v in p["prompts"].values())],
             functional=totals,contest_differences={g:sum(x) for g,x in contests.items()},cluster_case_weighted_delta_ci95=[draw[499],draw[19499]],
             chosen_line=response_line,changed_membership_vs_line=changed_set,pure_reordering_vs_line=changed_permutation,
             public_one_failure=cases_one_failure,primary_disagreements=disagreements,public_plus_all_hidden_types=all_three)
    write("audit.json",out,verify=verify)
    print(out)


if __name__=="__main__":
    import sys
    audit("--verify" in sys.argv)
