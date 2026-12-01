"""Audit chronological rankings and positive cross-task path reuse from original editor coordinates."""
from collections import Counter,defaultdict,deque
from hashlib import sha256
from pathlib import Path
import sys
from ancestry import HERE,OLD,check,read,store
EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round61/frontier_proof"))
from check_frames import frame,inner_scoremap,varint


def main():
    chains=read(HERE/"ancestry.json.gz")
    check(chains)
    order=chains["order"]
    original=EXP/"graph_memory_round57/agent_trace/prefixes.json.gz"
    assert sha256(original.read_bytes()).hexdigest()==read(OLD/"sources.json")["coordinates_sha256"]
    sessions={(t["actor"],t["issue"]):[(i,e[1]) for i,e in enumerate(t["events"]) if len(e)==3 and e[2]]
              for t in read(original) if t["repo"]=="sphinx-doc/sphinx" and t["issue"] in order}
    actors=sorted({a for a,_ in sessions})
    raw=read(HERE/"runs.json.gz")
    expected=defaultdict(list)
    tally=Counter()
    recent=deque(maxlen=32)
    edges=[]
    mapper={}
    initial=read(OLD/(order[0]+".json.gz"))["rows"]
    for ix,issue in enumerate(order):
        segments=initial if ix==0 else [(v[1],v[4]) for v in chains["arcs"][ix-1]["rows"]]
        for _,names in segments:
            ids=[mapper.setdefault(n,len(mapper)) for n in names]
            recent.append(ids)
            if 2<=len(ids)<=64:
                edges.append(set(ids))
        tie=Counter(i for row in recent for i in row)
        for actor in actors:
            earlier={p for before in order[:ix] for _,p in sessions[actor,before]}
            for step,path in sessions[actor,issue]:
                known=mapper.get(path,-1)
                scores=Counter()
                for e in edges:
                    if known in e:
                        scores.update(e-{known})
                ranks=sorted(range(len(mapper)),key=lambda i:(-scores[i],-tie[i],i))
                top=[[i,scores[i]] for i in ranks if i!=known][:8]
                vals=sorted(scores.values(),reverse=True)
                cutoff=vals[11] if len(vals)>=12 else 1
                packet=frame(0,inner_scoremap({i:x for i,x in scores.items() if x>=cutoff}))
                expected[actor].append((issue,step,path,known,top,packet))
                tally["cross_task_same_path"]+=int(path in earlier)
                tally["original_windows"]+=1
                tally["supported_windows"]+=int(bool(scores))
    for k,c in raw["runs"].items():
        actor=k.split("/",2)[-1]
        for row,(issue,step,p,f,rank,packet) in zip(c["rows"],expected[actor],strict=True):
            assert [row["issue"],row["step"],row["path"],row["anchor"],row["rank"]]==[issue,step,p,f,rank]
            if row["req"]:
                assert bytes.fromhex(row["req"])==frame(4,varint(f+1))
                assert bytes.fromhex(row["reply"])==packet
                tally["matched_exchanges"]+=1
            tally["matched_ordered_ranks"]+=1
    out=dict(checks=dict(tally),input_hash=sha256(original.read_bytes()).hexdigest(),
             arcs_sha256=sha256((HERE/"ancestry.json.gz").read_bytes()).hexdigest(),
             replay_sha256=sha256((HERE/"runs.json.gz").read_bytes()).hexdigest())
    dest=HERE/"audit.json"
    if "--verify" in sys.argv:
        assert read(dest)==out
    else:
        store(dest,out)
    print(out["checks"])


if __name__=="__main__":
    main()
