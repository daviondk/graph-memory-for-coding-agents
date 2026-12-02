"""Reversible append-only archive plans. Only the arriving event is passed to append()."""
import importlib.util
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
R69=HERE.parents[1]/"graph_memory_round69"
spec=importlib.util.spec_from_file_location("r69_rare_codec",R69/"codec/bench.py")
codec=importlib.util.module_from_spec(spec)
spec.loader.exec_module(codec)
from index import DeadlineIndex,SuffixStates
from plans import H,K,encode_list,entries,ready
from storage import wrap
from reach import postings

MODES=("raw","tagged","answers_raw")


class OnlineEncoder:
    def __init__(self,mode):
        self.mode=mode
        self.sid=None

    def append(self,sid,t,den,paths):
        raw=encode_list((den,*paths))
        if self.mode=="raw":
            return raw
        if self.sid!=sid:
            assert t==0
            self.sid=sid
            if self.mode=="tagged":
                self.index=DeadlineIndex(H,K)
                self.last={}
            else:
                self.index=SuffixStates(H,K)
        self.index.add((den,paths))
        if self.mode=="answers_raw":
            groups=[s.winners for s in reversed(self.index.states)]
            return wrap(ready(groups),raw)
        changes={}
        earliest=max(0,t-H+1)
        for pos,file in enumerate(paths):
            threshold=self.index.deadlines.get(file,-1)
            if threshold>=earliest and threshold>self.last.get(file,-1):
                if pos>=K:
                    changes[file]=t-threshold
                self.last[file]=threshold
        return codec.TAG+wrap(entries(changes),raw) if changes else raw


def panels():
    for label,filename in (("swe","reachability/swe.json.gz"),("swe-agent","transfer/swe-agent.json.gz")):
        rows=codec.read(R69/filename)
        yield label,[[(d,tuple(ps)) for _,d,ps in es] for _,es in sorted(rows.items()) if es]
    for label,streams in codec.shared.data():
        if label=="topics":
            yield label,streams


def batches(streams,ratio,absent):
    events=[]
    queries=[]
    for sid,seq in enumerate(streams):
        for t,(den,paths) in enumerate(seq):
            available=min(t+1,H)
            packet=[]
            for j in range(ratio):
                length=available if j==0 else 1+(t+j)%available
                left=t-length+1
                file=None if j%2==0 else (absent if j==7 else paths[(t+j)%len(paths)])
                truth=postings(seq[left:t+1],K)
                packet.append(((sid,left,t,file),tuple(sorted(truth)) if file is None else file in truth))
            events.append((sid,t,den,paths))
            queries.append(packet)
    return events,queries
