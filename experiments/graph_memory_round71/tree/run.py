"""Post-hoc archive audit for one active checkpoint. Source weights remain exact."""
import gzip
import json
from collections import defaultdict
from fractions import Fraction
from prepare import HERE,save,verify_mode


def path_to_root(node,states,root):
    rev=[]
    while node in states and node not in rev:
        rev.append(node)
        if node==root:
            return tuple(reversed(rev)),"ok"
        node=states[node]["parent"]
    return (),("cycle" if node in rev else "missing_parent")


def ranked_files(pairs):
    return tuple(dict.fromkeys(f for rank,f in sorted(pairs,key=lambda item:item[0])))


def ranking(observations):
    total=defaultdict(Fraction)
    bestpos={}
    contributing=defaultdict(list)
    for origin,files in sorted(observations.items()):
        for pos,f in enumerate(files,1):
            total[f]+=Fraction(1,len(files))
            bestpos[f]=min(pos,bestpos.get(f,pos))
            contributing[f].append(origin)
    order=sorted(total,key=lambda f:(-total[f],bestpos[f],f))
    return [dict(file=f,score=str(total[f]),position=bestpos[f],sources=contributing[f]) for f in order]


def main():
    raw=json.loads(gzip.decompress((HERE/"projection.json.gz").read_bytes()))
    states={s["id"]:s for s in raw["states"]}
    root,=[n for n,s in states.items() if s["state"]=="Pending" and s["parent"] is None]
    chain,issues={},{}
    for node in sorted(states):
        parents,why=path_to_root(node,states,root)
        if why=="ok":
            chain[node]=parents
        else:
            issues[node]=why
    parent_ids={states[n]["parent"] for n in chain}
    leaves=sorted(set(chain)-parent_ids)
    lists={n:ranked_files(states[n]["explicit_spans"]) for n in chain if states[n]["explicit_spans"]}
    unique={n:val for n,val in lists.items() if not any(lists.get(p)==val for p in chain[n][:-1])}
    full=ranking(unique)
    all_three=[r["file"] for r in full[:3]]
    rows=[]
    for leaf in leaves:
        local={n:v for n,v in unique.items() if n in chain[leaf]}
        own=ranking(local)
        files={f for ls in local.values() for f in ls}
        top=[r["file"] for r in own[:3]]
        alien=[p for p in all_three if p not in files]
        corroborated=[r["file"] for r in full[:3] if r["file"] in files and set(r["sources"])-local.keys()]
        rows.append(dict(leaf=leaf,checkpoint=states[leaf]["has_checkpoint"],ancestry=chain[leaf],
                         sources=sorted(local),other_sources=sorted(unique.keys()-local.keys()),local_ranking=own,
                         own_top3=top,flat_top3=all_three,foreign_top3=alien,
                         own_top3_displaced=[p for p in top if p not in all_three],
                         top3_own_with_foreign_support=corroborated))
    out=dict(roots=[root],states=len(states),root_component=len(chain),invalid=issues,missing_parent_ids={n:states[n]["parent"] for n in issues},
             timestamped=sum(s["has_timestamp"] for s in states.values()),
             source_states={n:dict(name=states[n]["state"],parent=states[n]["parent"],spans=len(states[n]["explicit_spans"]),files=fs)
                            for n,fs in unique.items()},discarded_inherited_observations=sorted(lists.keys()-unique.keys()),
             flat=full,leaves=rows,total_foreign=sum(len(x["foreign_top3"]) for x in rows),changed=sum(x["own_top3"]!=all_three for x in rows),
             leaves_with_contamination=sum(bool(x["foreign_top3"]) for x in rows),
             pairs_own_plus_foreign=sum(len(x["top3_own_with_foreign_support"]) for x in rows))
    save(HERE/"results.json",out,verify_mode())
    print(out["total_foreign"],out["leaves_with_contamination"],out["pairs_own_plus_foreign"])


if __name__=="__main__":
    main()
