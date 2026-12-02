"""Evaluate strictly ancestral file-address memory at all observable read nodes."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from random import Random
from statistics import mean
import argparse
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import replay
from replay import prior

K=8
PLANS=(*replay.PLANS,"SEARCH+READ","SEARCH+EDIT","FIRST3","LAST3","SAMPLE3","FIRSTK")
INDEX={p:i for i,p in enumerate(PLANS)}
SCOPES=("old","lateral","continuation","other_section")
SEED=790802


def fingerprint(seq):
    return sha256(repr(seq).encode()).hexdigest()[:20]


def trees():
    ref,_=prior.panel()
    sources=prior.read(prior.OLD/"sources.json.gz")
    actions=prior.read(prior.OLD/"actions.json.gz")
    sources["independent"]=prior.read(prior.TRANSFER/"trees.json.gz")
    actions["independent"]=prior.read(prior.TRANSFER/"feedback.json.gz")
    out={}
    for fam,bank in sources.items():
        for src in bank:
            key=src["id"];uid=prior.task_id(key)
            if (fam,uid) not in ref:
                continue
            base=ref[fam,uid];old_nodes=set(base["nodes"])
            section,main=prior.path_for(fam,src)
            main=set(n["id"] for n in main)
            if fam=="codestory":
                feedback={(j,i):(k,p) for j,i,k,p in actions[fam][key]}
                sections=[]
                for j,s in enumerate(src["sections"]):
                    if not s["align"] or not s["first"]:
                        continue
                    nodes={n["id"]:n for n in s["nodes"]}
                    ch=[nodes[i] for i in s["first"]]
                    assert all(n["fully_observed"] for n in ch)
                    assert all(b["parent"]==a["id"] for a,b in zip(ch,ch[1:]))
                    sections.append((j,ch))
            else:
                feedback={(0,int(i)):pair for i,pair in actions[fam][key].items()}
                sections=[(0,src["nodes"])]
            task={}
            for j, nodes in sections:
                by_id={n["id"]:n for n in nodes}
                for n in nodes:
                    i=n["id"]
                    parent=(j,n["parent"]) if n["parent"] in by_id else None
                    if fam!="codestory":
                        assert (n["parent"] is None)==(parent is None)
                    ptype=("other_section" if j!=section else "old" if i in old_nodes else
                           "continuation" if i in main else "lateral")
                    assert not (fam=="codestory" and ptype=="lateral")
                    action=feedback.get((j,i))
                    action=[{"edit":"e","read":"r"}[action[0]],action[1]] if action else None
                    task[j,i]=dict(parent=parent,scope=ptype,action=action,row=n["fs"],tid=n.get("tid"))
            out[fam,uid]=task
    assert out.keys()==ref.keys()
    return out


class State(replay.Memory):
    def __init__(self,plan):
        super().__init__(plan if plan in replay.PLANS else "MIX-LRU",K)
        self.method=plan

    def clone(self):
        child=State(self.method)
        child.cold=self.cold.copy()
        child.hot=self.hot.copy()
        return child

    def apply(self,n,sample):
        action=n["action"]
        if action and not ((self.method=="SEARCH+READ" and action[0]=="e") or
                           (self.method=="SEARCH+EDIT" and action[0]=="r")):
            self.write(*action)
        row=n["row"]
        if self.method=="FIRST3":row=row[:3]
        elif self.method=="LAST3":row=row[-3:]
        elif self.method=="FIRSTK":row=row[:K]
        elif self.method=="SAMPLE3":row=sample
        for p in reversed(row):self.write("w",p)


def one(fam,uid,task):
    children=defaultdict(list)
    sample={}
    for pair,n in task.items():
        children[n["parent"]].append(pair)
        ranks=sorted(range(len(n["row"])),key=lambda i:sha256(f"{fam}/{uid}/{pair[0]}/{pair[1]}/{i}".encode()).digest())
        sample[pair]=[n["row"][i] for i in sorted(ranks[:3])]
    visits=set();reads=[];local_cost=defaultdict(Counter)
    stack=[(node,[]) for node in sorted(children[None],reverse=True)]
    after={}
    while stack:
        key,anc=stack.pop()
        assert key not in visits
        visits.add(key)
        n=task[key]
        parent=n["parent"]
        states=({p:State(p) for p in PLANS} if parent is None else {p:s.clone() for p,s in after[parent].items()})
        assert set(anc)==set(path_from_parent(task,key))
        a=n["action"];r=n["row"];scope=n["scope"]
        if a and a[0]=="r":
            target=a[1]
            hit=[int(states[p].resident(target)) for p in PLANS]
            # Replay in the opposite direction: recover the root-to-parent chain from raw parent links.
            order=path_from_parent(task,key)
            independent={}
            for p in PLANS:
                clone=State(p)
                for previous in order:
                    clone.apply(task[previous], sample[previous])
                assert (clone.hot,clone.cold)==(states[p].hot,states[p].cold)
                independent[p]=int(clone.resident(target))
            assert hit==[independent[p] for p in PLANS]
            search_seen=any(target in task[t]["row"] for t in order)
            action_seen={task[t]["action"][0] for t in order if task[t]["action"] and task[t]["action"][1]==target}
            why="".join(sorted(action_seen | ({"w"} if search_seen else set()))) or "new"
            call=fingerprint(n["tid"]) if n["tid"] else None
            tids=[task[t]["tid"] for t in order]
            # The root node may carry an empty placeholder; interior gaps make provenance ambiguous.
            if tids and not tids[0]:tids=tids[1:]
            prefix=fingerprint(tids) if all(tids) else None
            reads.append(dict(node=list(key),scope=scope,target=target,hit=hit,why=why,call=call,prefix=prefix))
        for p,st in states.items():
            st.cost.clear()
            st.apply(n,sample[key])
            dst=local_cost[p]
            for counter,val in st.cost.items():
                if counter=="peak":dst[counter]=max(dst[counter],val)
                else:dst[counter]+=val
        assert states["FIRSTK"].cold==states["MIX-LRU"].cold
        assert states["FIRSTK"].hot==states["MIX-LRU"].hot==[]
        after[key]=states
        for child in sorted(children[key],reverse=True):
            stack.append((child,anc+[key]))
    assert visits==set(task)
    return dict(family=fam,uid=uid,nodes=len(task),scope_nodes=dict(Counter(n["scope"] for n in task.values())),
                parents_with_siblings=sum(k is not None and len(v)>1 for k,v in children.items()),
                reads=sorted(reads,key=lambda r:r["node"]),cost=dict(local_cost))


def path_from_parent(task,key):
    seen=set()
    out=[]
    k=task[key]["parent"]
    while k is not None:
        assert k not in seen
        seen.add(k);out.append(k);k=task[k]["parent"]
    return list(reversed(out))


def effect(records):
    if not records:return None
    d=[100*(ha-hb)/n for ha,hb,n in records]
    rng=Random(SEED)
    values=sorted(sum(rng.choices(d,k=len(d)))/len(d) for _ in range(10000))
    return dict(delta_pp=mean(d),ci95_pp=[values[int(q*(len(values)-1))] for q in (.025,.975)],
                improved_tasks=sum(x>0 for x in d),harmed_tasks=sum(x<0 for x in d))


def summarize(rows,scope,filter_calls=False):
    tally=Counter();counts=Counter();reasons=Counter()
    per={p:[] for p in PLANS}
    for task in rows:
        reads=[r for r in task["reads"] if scope=="all" or (scope=="new" and r["scope"]!="old") or scope==r["scope"]]
        if filter_calls:
            groups=defaultdict(list)
            for r in reads:groups[r["call"]].append(r)
            counts["without_id"]+=len(groups.pop(None,[]))
            counts["unique_ids"]+=len(groups)
            kept=[]
            for g in groups.values():
                counts["repeat_occurrences"]+=len(g)-1
                counts["different_decisions"]+=len({tuple(r["hit"]) for r in g})>1
                if any(r["prefix"] is None for r in g) or len({(r["target"],r["prefix"]) for r in g})!=1:
                    counts["ambiguous_ids"]+=1
                else:
                    kept.append(g[0])
            reads=kept
        counts["tasks_all"]+=1;counts["reads"]+=len(reads)
        if not reads:continue
        counts["tasks_with_reads"]+=1
        reasons.update(r["why"] for r in reads)
        for p,i in INDEX.items():
            v=sum(r["hit"][i] for r in reads)
            tally[p]+=v
            per[p].append((v,len(reads)))
    diffs={}
    for a,b in (("MIX-LRU","SEARCH-LRU"),("MIX-LRU","SEARCH+READ"),("MIX-LRU","SEARCH+EDIT"),("FIRST3","MIX-LRU"),
                 ("FIRST3","LAST3"),("FIRST3","SAMPLE3"),("DIRECT-PROTECT","MIX-LRU")):
        vals=[(x,y,n) for (x,n),(y,k) in zip(per[a],per[b],strict=True) if n==k]
        diffs[a+" vs "+b]=effect(vals)
    return dict(counts=dict(counts),hits=tally,provenance=reasons,
                task_macro={p:mean(v/n for v,n in per[p]) if per[p] else None for p in PLANS}, contrasts=diffs)


def synthetic_fork():
    def node(parent,kind=None,path=None,row=()):
        return dict(parent=parent,scope="lateral",action=[kind,path] if kind else None,row=list(row),tid=None)
    mock={(0,0):node(None,row=[7]),(0,1):node((0,0),"r",99),
          (0,2):node((0,0),"r",99),(0,3):node((0,2),"r",99)}
    rows=one("fixture","fixture",mock)["reads"]
    assert [r["hit"][INDEX["MIX-LRU"]] for r in rows]==[0,0,1]
    assert [r["hit"][INDEX["SEARCH-LRU"]] for r in rows]==[0,0,0]


def run():
    synthetic_fork()
    data=trees()
    rows=[one(f,u,s) for (f,u),s in sorted(data.items())]
    initial={(r["family"],r["uid"]):r for r in prior.read(HERE.parent/"trace.json.gz")}
    out={}
    ref={(r['family'],r['uid']):r for r in prior.read(OBS_PROJECTION)}
    for row in rows:
        old=initial[row["family"],row["uid"]]
        known=[r for r in row["reads"] if r["scope"]=="old"]
        # Chronology can differ from node-number sort on general trees. The central chain
        # follows explicit parent order. Use the archived sequence of nodes.
        case=ref[row["family"],row["uid"]]
        order={v:i for i,v in enumerate(case["nodes"])}
        known.sort(key=lambda r:order[r["node"][1]])
        assert [x["why"] for x in known]==old["read_provenance"]
        for p in replay.PLANS:
            assert [x["hit"][INDEX[p]] for x in known]==old["results"]["8"][p]["hit"]
    for f in sorted({r["family"] for r in rows}):
        rr=[r for r in rows if r["family"]==f]
        totals={}
        for p in PLANS:
            totals[p]={k:(max if k=="peak" else sum)(r["cost"][p].get(k,0) for r in rr)
                       for k in ("writes","resident_writes","inserts","evictions","peak")}
        out[f]=dict(scopes={k:summarize(rr,k) for k in ("all","new",*SCOPES)},cost=totals,
                    nodes=sum(r["nodes"] for r in rr),parents_with_siblings=sum(r["parents_with_siblings"] for r in rr),
                    scope_nodes={s:sum(r["scope_nodes"].get(s,0) for r in rr) for s in SCOPES})
        if f=="codestory":
            out[f]["deduplicated_calls"]={k:summarize(rr,k,True) for k in ("all","new")}
    return dict(plans=PLANS,panels=out,sources=prior.sources()),rows


OBS_PROJECTION=prior.HERE/"projection.json.gz"
if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    summary,rows=run()
    for path,val in (("summary.json",summary),("reads.json.gz",rows)):
        replay.write_or_check(HERE/path,val,args.verify)
    for fam,panel in summary["panels"].items():
        for s in ("all","new","lateral","continuation","other_section"):
            a=panel["scopes"][s]
            print(fam,s,a["counts"],{p:a["hits"].get(p,0) for p in ("SEARCH-LRU","SEARCH+READ","SEARCH+EDIT","MIX-LRU","FIRST3","LAST3","SAMPLE3")})
