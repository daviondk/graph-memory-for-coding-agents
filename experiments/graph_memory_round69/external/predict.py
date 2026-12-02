"""Causal ranker. Consumes only observed responses plus address-free Read announcements."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path
from acquire import HERE
from prepare import keep


def append_missing(preferred,base):
    seen=set(preferred)
    return list(preferred)+[x for x in base if x not in seen]


def promote(base,candidate):
    if candidate is None or candidate in base[:2]:
        return base.copy()
    return base[:2]+[candidate]+[p for p in base[2:] if p!=candidate]


def session(observations):
    read_order={}
    any_order={}
    frequency=Counter()
    transitions,associations=Counter(),Counter()
    latest_switch={}
    source=None
    last_list=[]
    outputs=[]
    for point,kind,data in observations:
        if kind=="read":
            if source is not None:
                transitions[source,data]+=1
                if source!=data:
                    latest_switch[source]=data
            source=data
            frequency[data]+=1
            read_order[data]=point
            any_order[data]=(-point,0)
        elif kind=="search":
            last_list=data
            for idx,p in enumerate(data):
                any_order[p]=(-point,idx)
                frequency[p]+=1
                if source is not None:
                    associations[source,p]+=Fraction(1,len(data))
        else:
            assert kind=="ask"
            base=sorted(any_order,key=lambda p:(*any_order[p],p))
            seen_reads=sorted(read_order,key=read_order.get,reverse=True)
            ranks={
                "recency":base,
                "read_recency":append_missing(seen_reads,base),
                "last_search":append_missing(last_list,base),
                "frequency":sorted(base,key=lambda p:-frequency[p]),
                "last_switch":promote(base,latest_switch.get(source)),
            }
            for method in ("transition","association","graph"):
                best=None
                score=0
                for p in base[2:]:
                    t=transitions[source,p] if method!="association" else 0
                    a=associations[source,p] if method!="transition" else 0
                    if t+a>score:
                        score=t+a
                        best=p
                ranks[method]=promote(base,best)
            assert all(len(rank)==len(set(rank)) and set(rank)==set(base) for rank in ranks.values())
            outputs.append({"call":data,"available_at":point,"ranks":ranks})
    return outputs,{"transition_edges":len(transitions),"search_edges":len(associations),
                    "unique_edges":len(set(transitions)|set(associations)),"unique_paths":len(any_order)}


def run(work,verify):
    bank=json.loads(gzip.decompress((work/"observations.json.gz").read_bytes()))
    ranks,costs={},{}
    for key,trace in bank.items():
        ranks[key],costs[key]=session(trace["events"])
    keep(HERE/"predictions.json.gz",ranks,verify)
    keep(HERE/"observations.json.gz",bank,verify)
    keep(HERE/"costs.json.gz",costs,verify)
    seal={name:hashlib.sha256(gzip.decompress((parent/name).read_bytes())).hexdigest()
          for name,parent in [("ledger.json.gz",HERE),("observations.json.gz",HERE),
                              ("predictions.json.gz",HERE),("costs.json.gz",HERE),("labels.json.gz",work)]}
    path=HERE/"seal.json"
    if verify:
        assert json.loads(path.read_bytes())==seal
    else:
        path.write_text(json.dumps(seal,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(len(bank),sum(map(len,ranks.values())))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work",type=Path)
    cli.add_argument("--verify",action="store_true")
    a=cli.parse_args()
    run(a.work,a.verify)
