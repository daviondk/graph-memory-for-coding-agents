"""Train compact, zero-error provenance routing codes on a disjoint set of projects."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
import gzip
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
HEADER=32
INDEX=16
PANELS=("Claude3","Claude4","Cursor1","Cursor2")


def require(ok,where):
    if not ok:
        raise ValueError(where)


def read(path):
    data=path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def store(name,obj,verify):
    path=HERE/name
    raw=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        data=path.read_bytes()
        require(raw==(gzip.decompress(data) if name.endswith(".gz") else data),name)
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


def checked(folder,name):
    path=folder/name
    require(sha256(path.read_bytes()).hexdigest()==read(folder/"source.json")["files"][name],name)
    return read(path)


def training_project(project):
    return sha256(("r83-provenance/"+project).encode()).digest()[0]<128


@dataclass
class Source:
    paths: tuple
    slots: tuple
    signature: int
    queries: list


def sessions(panel,train):
    if panel.startswith("Claude"):
        folder=EXP/"graph_memory_round71"/("next_read_external" if panel=="Claude3" else "next_read_replication")
        episodes=checked(folder,"episodes.json.gz")
        examples=[]
        for sid,episode in sorted(episodes.items()):
            if training_project(episode["project"])!=train:
                continue
            events=[(end,tuple(files)) for _,end,_,files in episode["search"]]
            clocks=[e for e,_ in events]
            queries=defaultdict(list)
            for start,end,ok,q in episode["reads"]:
                if ok and end is not None and q is not None:
                    old=bisect_left(clocks,start)-1
                    if old>=0:
                        queries[old].append((start,q))
            examples.append((sid,episode,events,queries))
    else:
        folder=EXP/"graph_memory_round82/replication"
        roster=checked(folder,"roster.json.gz")
        histories=checked(folder,"events.json.gz")
        examples=[]
        for sid,events in sorted(histories.items()):
            episode=roster[sid]
            if episode["run"]!=panel[-1] or training_project(episode["project"])!=train:
                continue
            queries=defaultdict(list)
            for i,(start,files) in enumerate(events[1:]):
                queries[i].append((start,files[0]))
            examples.append((sid,episode,events,queries))
    for sid,episode,events,queries in examples:
        slots=()
        records=[]
        for index,(_,files) in enumerate(events):
            paths=tuple(files)
            require(paths and len(paths)==len(set(paths)) and all(type(p) is int and p>=0 for p in paths),"source")
            bits=sum((v in paths)<<i for i,v in enumerate(slots))
            records.append(Source(paths,slots,bits,queries[index]))
            slots=tuple(dict.fromkeys(paths+slots))[:3]
        yield sid,episode["task"],episode["project"],records


def position(slots,target):
    return slots.index(target) if target in slots else 3


def canonical(seq):
    labels={}
    return tuple(labels.setdefault(x,len(labels)) for x in seq)


def codes(limit):
    partial=[0]
    def visit(maximum):
        if len(partial)==8:
            yield tuple(partial)
            return
        for code in range(min(limit-1,maximum+1)+1):
            partial.append(code)
            yield from visit(max(maximum,code))
            partial.pop()
    yield from visit(0)


def coordinate(bit_ids):
    return canonical(tuple((signature>>i)&1 for i in bit_ids) for signature in range(8))


def cells(code):
    return [tuple(i for i,c in enumerate(code) if c==value) for value in range(max(code)+1)]


def evidence_table():
    counts=Counter()
    tasks,projects=set(),set()
    sources=0
    for _,task,project,records in sessions("Claude3",True):
        tasks.add(task)
        projects.add(project)
        sources+=len(records)
        for rec in records:
            for _,q in rec.queries:
                counts[rec.signature,position(rec.slots,q),len(rec.paths),int(q in rec.paths)]+=1
    return counts,dict(tasks=len(tasks),projects=sorted(projects),sources=sources,requests=sum(counts.values()))


def rulebook(code,counts,signature_totals):
    # Records absent from the sample remain possible in each cell.
    book=[]
    for group in cells(code):
        decisions=[]
        for slot in range(4):
            support={(s>>slot)&1 for s in group} if slot<3 else {0,1}
            hits=sum(signature_totals[s,slot,1] for s in group)
            n=hits+sum(signature_totals[s,slot,0] for s in group)
            status=("member" if 1 in support else "absent") if len(support)==1 else "unknown"
            decisions.append([status,hits+1,n+2])
        book.append(decisions)
    return book


def action(rule,width):
    status,hits,total=rule
    if status=="absent":
        return "skip"
    if status=="member":
        return "fetch"
    return "fetch" if 8*(width+1)*(total-hits)<INDEX*total else "gate"


def read_cost(op,width,hit):
    return {"skip":0,"fetch":HEADER+8*(width+1),"gate":HEADER+INDEX+hit*8*(width+1)}[op]


def train():
    counts,roster=evidence_table()
    summary=Counter()
    for (sig,slot,_,hit),n in counts.items():
        summary[sig,slot,hit]+=n
    trained={}
    scores={}
    def evaluate(code):
        if code not in scores:
            book=rulebook(code,counts,summary)
            cost=sum(n*read_cost(action(book[code[s]][slot],w),w,hit)
                     for (s,slot,w,hit),n in counts.items())
            scores[code]=cost
        return scores[code],max(code)+1,code
    contests={}
    for b in (0,1,2):
        options=list(codes(1<<b))
        simple=[coordinate(ix) for ix in combinations(range(3),b)]
        best=min(options,key=evaluate)
        simple_best=min(simple,key=evaluate)
        contests[b]=dict(partitions=len(options),train_min=evaluate(best)[0],
                         tied=sum(evaluate(c)[0]==evaluate(best)[0] for c in options))
        winners={f"Partition{b}":best,f"Coordinate{b}":simple_best,f"Leading{b}":coordinate(range(b))}
        if b==0:
            winners={"Prior":best}
        for name,c in winners.items():
            trained[name]=dict(code=c,book=rulebook(c,counts,summary),train_read_cost=evaluate(c)[0])
    return dict(train=roster,contests=contests,routers=trained)


def decide(router,signature,slot,width):
    return action(router["book"][router["code"][signature]][slot],width)


def predict(model):
    results={}
    for panel in PANELS:
        for sid,task,project,records in sessions(panel,False):
            require(project not in model["train"]["projects"],"project leakage")
            rows=[]
            for rec in records:
                calls=[]
                for t,q in rec.queries:
                    slot=position(rec.slots,q)
                    actions=[decide(model["routers"][p],rec.signature,slot,len(rec.paths))
                             for p in sorted(model["routers"])]
                    calls.append([t,slot,actions])
                rows.append(dict(width=len(rec.paths),calls=calls))
            results[panel+"/"+sid]=dict(task=task,project=project,sources=rows)
    return results


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage",choices=["train","predict"])
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if args.stage=="train":
        model=train()
        store("router.json",model,args.verify)
        print({k:v for k,v in model["train"].items() if k!="projects"},len(model["train"]["projects"]),model["contests"])
    else:
        model=read(HERE/"router.json")
        out=predict(model)
        store("forecasts.json.gz",out,args.verify)
        print("sessions",len(out),"sealed plans",sorted(model["routers"]))
