"""Grade each aligned first-child section; de-duplicate only certified native call prefixes."""
from collections import Counter,defaultdict
from statistics import mean
from cohort import HERE,read,save,sha
from grade import intervals,rank


def metrics(rows):
    return dict(n=len(rows),with_history=sum(r["history"] for r in rows),with_gold=sum(bool(r["all"]) for r in rows),
                kinds=dict(Counter(r["kind"] for r in rows)),
                ranks={m:dict(hit1=sum(r[m]==1 for r in rows),hit3=sum(0<r[m]<=3 for r in rows),
                              mrr=mean(1/r[m] if r[m] else 0 for r in rows) if rows else None) for m in ("all","recent")},contrast=intervals(rows))


def main():
    seal=read(HERE/"alt-seal.json")
    assert all(sha((HERE/n).read_bytes())==v for n,v in seal.items())
    closed=read(HERE/"alt-closed-labels.json.gz")
    labels={(i,j,n):(k,file) for i,rs in closed.items() for j,n,k,file in rs}
    rows=[]
    for p in read(HERE/"alt-predictions.json.gz"):
        key=p["id"],p["section"],p["node"]
        if key in labels:
            kind,file=labels[key]
            rows.append(dict(id=key[0],section=key[1],node=key[2],history=bool(p["all"]),kind=kind,label=file,
                             all=rank(p["all"],file),recent=rank(p["recent"],file),chain=p["certified_chain"]))
    assert len(labels)==len(rows)
    facts=read(HERE/"alt-structure.json.gz")
    release={r["id"]:r["release"] for r in facts}
    out={}
    for rel in {r["release"] for r in read(HERE/"alt-cohort.json")["roster"]}:
        every=[r for r in rows if release[r["id"]]==rel]
        unique=[]
        seen=set()
        for r in every:
            k=(r["id"],*r["chain"]) if r["chain"] else ("uncertified",r["id"],r["section"],r["node"])
            if k not in seen:
                unique.append(r)
                seen.add(k)
        stats=Counter()
        selected=[f for f in facts if f["release"]==rel]
        for f in selected:
            stats.update(f["counts"])
            stats.update(f["availability"])
        leaves=[l for f in selected for l in f["leaves"]]
        out[rel]=dict(n=len(selected),stats=stats,branched_issues=sum(f["counts"].get("display_forks",0)>0 for f in selected),
                      certified_cross_issues=sum(bool(f["cross_section_forks"]) for f in selected),
                      cross_forks=sum(len(f["cross_section_forks"]) for f in selected),conflicts=sum(f["conflicting_tool_ids"] for f in selected),
                      leaves=len(leaves),complete_leaves=sum(l["monitoring_complete"] for l in leaves),
                      contaminated=sum(bool(l["exclusive"]) for l in leaves),changes=sum(l["own"]!=l["flat"] for l in leaves),
                      all_actions=metrics(every),deduplicated=metrics(unique),certified_action_occurrences=sum(bool(r["chain"]) for r in every))
    save(HERE/"alt-results.json",out)
    save(HERE/"alt-per-action.json.gz",rows)
    for k,v in out.items():print(k,v)


if __name__=="__main__":
    main()
