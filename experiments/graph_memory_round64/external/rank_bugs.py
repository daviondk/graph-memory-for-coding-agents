"""Run path BM25 and fixed R63 graph policies without access to downstream fix paths."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import importlib.util
from math import log
from collect import HERE, PROTOCOL, digest, read, tokens, write

POLICY=HERE.parents[1]/"graph_memory_round63/path_control/rank.py"
POLICY_SHA="d8e6e729902ef78dc37eb4e9b01407df2bc0a7fa582bc4c87836e798beec6f09"
INVENTORY_SHA="d415b0a72d0dda9fef8e281cc6386c025ec461a421e8c045b0c021daf96d9a80"
spec=importlib.util.spec_from_file_location("frozen_policy",POLICY)
policy=importlib.util.module_from_spec(spec); spec.loader.exec_module(policy)


@lru_cache(maxsize=40000)
def path_terms(p):
    return Counter(tokens(p))


def bm25(query,files):
    docs=[path_terms(f) for f in files]
    mean_length=sum(sum(d.values()) for d in docs)/len(docs) if docs else 0
    df=Counter()
    for doc in docs:
        df.update(doc.keys())
    idf={w:log(1+(len(docs)-df[w]+.5)/(df[w]+.5)) for w in query if df[w]}
    scores=[]
    for f,doc in zip(files,docs,strict=True):
        norm=1.2*(.25+.75*sum(doc.values())/mean_length) if mean_length else 1.2
        score=sum(idf[w]*doc[w]*2.2/(doc[w]+norm) for w in sorted(doc.keys() & idf.keys()))
        scores.append((f,score))
    return sorted(scores,key=lambda fs:(-fs[1],fs[0]))[:20]


def anchors(mentions,files):
    names=set(files)
    basenames=defaultdict(list)
    for f in files: basenames[f.split("/")[-1]].append(f)
    found={}
    for mention in mentions:
        components=[x for x in mention.split("/") if x not in ("",".","..")]
        if not components: continue
        if mention in names:
            found[mention]=[mention,"exact"]; continue
        # Longest exact repo-relative suffix can identify a path in a local traceback.
        for start in range(len(components)-1):
            candidate="/".join(components[start:])
            if candidate in names:
                found[mention]=[candidate,"suffix"]; break
        else:
            matches=basenames.get(components[-1],[])
            if len(matches)==1:
                found[mention]=[matches[0],"unique_basename"]
    return found


def project(past,paths,selected):
    idx={p:i for i,p in enumerate(paths)}
    events=[]
    for a in selected:
        slots=[]
        for sha,size,files in past:
            if a in files:
                assert 2<=size<=20 and len(files)==size
                slots.append([sha,size,sorted(idx[f] for f in files if f in idx and f not in selected)])
                if len(slots)==8: break
        events.append(slots)
    return dict(paths=paths,anchors=selected,events=events)


def apply_policy(q,row):
    size=len(row["paths"])
    if size==20:
        return policy.build_row(q,row)
    from fractions import Fraction
    paths=row["paths"]
    selected=set(row["anchors"])
    mobile=[i for i,p in enumerate(paths) if p not in selected]
    similar={i:max((policy.similarity(a,paths[i]) for a in selected),default=(0,0,0,0,0)) for i in mobile}
    raw={i:0 for i in mobile}
    for episode in row["events"]:
        for _,_,indices in episode:
            for i in indices: raw[i]+=1
    blocks=defaultdict(list)
    for i in mobile: blocks[similar[i]].append(i)
    placebo={}
    for group in blocks.values():
        members=sorted(group,key=lambda i:(digest((q+chr(0)+paths[i]).encode()),i))
        for i,j in zip(members,members[1:]+members[:1]): placebo[i]=raw[j]
    path=policy.votes(similar,any); history=policy.votes(raw,bool); shuffled=policy.votes(placebo,bool)
    ranks={}
    for method,signals in (("native",()),("path",(path,)),("history",(history,)),("path_history",(path,history)),("path_reassigned",(path,shuffled))):
        order=iter(sorted(mobile,key=lambda i:-sum((v[i] for v in signals),Fraction(1,9+i))))
        ranks[method]=[next(order) if i in mobile else i for i in range(size)]
    return ranks,dict(mobile=len(mobile),path_positive=sum(map(any,similar.values())),history_positive=sum(bool(v) for v in raw.values()),
                      nontrivial_blocks=sum(len(v)>1 for v in blocks.values()),exchangeable=sum(len(v) for v in blocks.values() if len(v)>1),
                      assignments_changed=sum(raw[i]!=placebo[i] for i in mobile))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    assert digest(POLICY.read_bytes())==POLICY_SHA
    assert digest((HERE/"PROTOCOL_RU.md").read_bytes())==PROTOCOL
    assert digest((HERE/"inventory.json.gz").read_bytes())==INVENTORY_SHA
    manifest=read("inventory.json.gz")["selected"]
    source=read("source.json.gz")["rows"]
    results={}; actors={}
    for q,snapshot in sorted(source.items()):
        r=manifest[q]
        files=snapshot["tree"]
        pool=bm25(r["terms"],files)
        paths=[p for p,score in pool]
        found=anchors(r["mentions"],files)
        explicit=sorted({p for p,_ in found.values()})
        inferred=explicit or ([paths[0]] if pool and pool[0][1]>0 else [])
        results[q]={}
        actors[q]=dict(pool=pool,anchor_matches=found,stored={})
        for mode,selected in (("explicit",explicit),("with_inferred",inferred)):
            row=project(snapshot["past"],paths,selected)
            ranks,notes=apply_policy(q,row)
            actors[q]["stored"][mode]=dict(anchors=selected,events=row["events"],coverage=notes)
            results[q][mode]=ranks
    write("actor-inputs.json.gz",actors,args.verify)
    write("ranks.json.gz",results,args.verify)
    receipt=dict(queries=len(results),registry=INVENTORY_SHA,
                 source=digest((HERE/"source.json.gz").read_bytes()),actor=digest((HERE/"rank_bugs.py").read_bytes()),
                 projection=digest((HERE/"actor-inputs.json.gz").read_bytes()),
                 ranks=digest((HERE/"ranks.json.gz").read_bytes()),policy=POLICY_SHA,protocol=PROTOCOL,
                 methods=list(policy.METHODS),explicit_count=sum(bool(a["anchor_matches"]) for a in actors.values()),
                 min_pool=min((len(a["pool"]) for a in actors.values()),default=0))
    write("seal.json",receipt,args.verify)
    print(receipt)


if __name__=="__main__":
    main()
