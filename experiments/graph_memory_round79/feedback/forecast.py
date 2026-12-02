"""Source-bounded forecast. A recipient can only see records from confirmed Git ancestors."""
from collections import Counter, defaultdict
from hashlib import sha256
import argparse
import gzip
import json
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
ARCH=EXP/"graph_memory_round78/abstain/architecture"
OLD=EXP/"graph_memory_round77/deploc"
ANCESTRY=ARCH/"order/ancestry"
SOURCES=(ARCH/"rankings.jsonl.gz", OLD/"inputs.jsonl.gz", OLD/"labels.jsonl.gz",
         ARCH/"order/calendar.json",ANCESTRY/"ancestry.json",ANCESTRY/"refined.json")
WRITERS=("proposal","outcome")
KEYS=("edge","frequency")


def load(path):
    data=path.read_bytes()
    if path.suffix==".gz":
        data=gzip.decompress(data)
    if ".jsonl" in path.name:
        return [json.loads(line) for line in data.splitlines()]
    return json.loads(data)


def canonical(x):
    return (json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()


def save(path,x,verify):
    raw=canonical(x)
    if verify:
        old=path.read_bytes()
        assert (gzip.decompress(old) if path.suffix==".gz" else old)==raw,path.name
    else:
        path.write_bytes(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def stable(path):
    return sha256(("R79/"+path).encode()).hexdigest(),path


def histories():
    proof=load(ANCESTRY/"ancestry.json")["proofs"]
    refined={(v["donor"],v["target"]) for v in load(ANCESTRY/"refined.json")["refined_pairs"]}
    calendar={r["id"]:r for r in load(ARCH/"order/calendar.json")["rows"]}
    assert refined=={(r["donor"],r["target"]) for r in proof if r["value"]=="unknown"}
    donors={k:[] for k in calendar}
    for r in proof:
        d,t=r["donor"],r["target"]
        assert d!=t and calendar[d]["timestamp"]<calendar[t]["timestamp"] and calendar[d]["repo"]==calendar[t]["repo"]
        if r["value"]=="yes" or (d,t) in refined:
            donors[t].append(d)
    assert sum(map(len,donors.values()))==191
    return calendar,donors


def writers(rank,changes):
    m=min(4,len(rank),len(changes))
    verified=[p for p in rank if p in changes]
    supplemental=sorted(changes-set(verified),key=stable)
    return {"proposal":list(rank[:m]),"outcome":(verified+supplemental)[:m]}


class Existence:
    def __init__(self,verify):
        self.verify=verify
        self.path=HERE/"existence.json"
        self.records=load(self.path) if verify else {}
        self.used=set()

    def check(self,repo,base,path):
        q=PurePosixPath(path)
        assert not q.is_absolute() and ".." not in q.parts and "\\" not in path
        key=repo+"@"+base+"/"+path
        self.used.add(key)
        if key not in self.records:
            if self.verify:
                raise ValueError("Missing sealed HEAD result for "+key)
            url="https://raw.githubusercontent.com/"+repo+"/"+base+"/"+quote(path,safe="/")
            req=Request(url,method="HEAD",headers={"User-Agent":"graph-memory-public-path-check"})
            try:
                with urlopen(req,timeout=10) as result:
                    code=result.status
            except HTTPError as e:
                code=e.code
                e.close()
            except (TimeoutError,URLError):
                code=0
            self.records[key]=code
        return self.records[key]

    def finish(self):
        assert self.used==set(self.records)
        save(self.path,self.records,self.verify)


def select(rank,observations,lookup):
    if len(rank)<4:
        return {key:{"closed":None,"open":None,"probes":[]} for key in KEYS}
    anchors=set(rank[:3])
    internal=rank[3:]
    remain=set(rank)
    counts={key:Counter() for key in KEYS}
    for donor in observations:
        assert len(set(donor))==len(donor)<=4
        counts["frequency"].update(donor)
        if anchors.intersection(donor):
            counts["edge"].update(donor)
    output={}
    for key in KEYS:
        score=counts[key]
        local=max(internal,key=score.__getitem__)
        # Independent scalar re-count over the individual donor records.
        def naive(c):
            return sum(c in row and (key=="frequency" or any(a in row for a in rank[:3])) for row in observations)
        assert all(score[c]==naive(c) for c in set(score)|set(internal))
        assert local==min(internal,key=lambda c:(-naive(c),internal.index(c)))
        novel=sorted((p for p,s in score.items() if p not in remain and s>score[local]),
                     key=lambda p:(-score[p],stable(p)))
        chosen=local
        tested=[]
        for path in novel[:8]:
            code=lookup(path)
            tested.append([path,code])
            if code==200:
                chosen=path
                break
        output[key]=dict(closed=local,open=chosen,probes=tested)
    return output


def run(verify):
    calendar,ancestors=histories()
    source=load(ARCH/"rankings.jsonl.gz")
    loc=[dict(method="locagent",repo=r["repo"],run=r["run"],id=r["id"],files=r["ranking"])
         for r in load(OLD/"inputs.jsonl.gz")]
    raw=source+loc
    labels={r["id"]:set(r["gold"]) for r in load(OLD/"labels.jsonl.gz")}
    assert set(labels)==set(calendar)
    groups=defaultdict(dict)
    for r in raw:
        ranking=list(dict.fromkeys(r["files"]))
        assert ranking==r["files"]
        groups[r["method"],r["run"]][r["id"]]=ranking
    exists=Existence(verify)
    forecasts=[]
    writes=[]
    for (method,run),ranks in sorted(groups.items()):
        bank={k:writers(ranks[k],labels[k]) for k in ranks}
        writes.extend(dict(method=method,run=run,id=k,**obs) for k,obs in sorted(bank.items()))
        for task,rank in sorted(ranks.items()):
            # Labels/donors are never passed to the reader; expose only historical records
            # after validating the exact time and ancestry relation.
            leases=sorted(ancestors[task])
            reduced={k:writers(ranks[k],labels[k]) for k in leases}
            assert task not in reduced and list(reduced.values())==[bank[k] for k in leases]
            repo,base=calendar[task]["repo"],calendar[task]["base"]
            lookup=lambda p: exists.check(repo,base,p)
            policies={}
            for name in WRITERS:
                observations=[reduced[k][name] for k in leases]
                policies[name]=select(rank,observations,lookup)
            forecasts.append(dict(method=method,run=run,id=task,rank=rank,ancestors=leases,policies=policies))
    assert len(forecasts)==348 and all(len(r["proposal"])==len(r["outcome"]) for r in writes)
    exists.finish()
    save(HERE/"predictions.json.gz",forecasts,verify)
    save(HERE/"writes.json.gz",writes,verify)
    seal={p.relative_to(EXP).as_posix():sha256(p.read_bytes()).hexdigest()
          for p in (*SOURCES,HERE/"PROTOCOL_RU.md",HERE/"forecast.py",HERE/"predictions.json.gz",HERE/"writes.json.gz",exists.path)}
    save(HERE/"seal.json",seal,verify)
    print("Forecasts",len(forecasts),"donor pairs",sum(map(len,ancestors.values())),
          "distinct HEAD statuses",dict(Counter(exists.records.values())))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    run(cli.parse_args().verify)
