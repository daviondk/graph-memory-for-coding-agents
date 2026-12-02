"""Rebuild every retained window from its literal edges and audit all physical stores."""
from collections import Counter
from fractions import Fraction
from math import lcm
from random import Random
from data import HERE, WINDOWS, fingerprint, load
from plans import BOTTOM, PLANS, SCALE, Guard3, Heap, Scan


def oracle(events,w):
    history=[]
    end=0
    for i,paths in enumerate(events):
        end+=len(paths)
        history.append((i,paths,end))
        window=history[-w:]
        scale=lcm(*(len(event) for _,event,_ in window))
        scores,last,tags=Counter(),{},{}
        for event_id,event,event_end in window:
            for pos,p in enumerate(event):
                scores[p]+=scale//len(event)
                last[p]=event_id,-pos
                tags[p]=event_end-pos
        top=sorted(scores,key=lambda p:(scores[p],last[p]),reverse=True)[:3]
        rows={p:(Fraction(v*SCALE,scale),tags[p],p) for p,v in scores.items()}
        yield top,rows,sum(len(event) for _,event,_ in window)


def validate(state,reference,top):
    if isinstance(state,Heap):
        heap=list(state.heap)
        assert all(heap[(i-1)//2]>=heap[i] for i in range(1,len(heap)))
        assert {p:i for i,(_,_,p) in enumerate(heap)}==state.location and len(heap)==len(state.location)
        assert {r[2]:r for r in heap}==reference
    elif isinstance(state,Scan):
        assert state.rows==reference
        if isinstance(state,Guard3):
            cached=[r for r in state.winners if r is not BOTTOM]
            assert [r[2] for r in cached]==top and all(dict.__getitem__(state.rows,r[2]) is r for r in cached)
            outside=max((v for k,v in reference.items() if k not in top),default=BOTTOM)
            assert state.cap>=outside


def examine(events,w,frozen=None,append_reference=None):
    gold=list(oracle(events,w))
    expected=[r[0] for r in gold]
    if frozen is not None:
        mark=fingerprint(expected)
        assert set(frozen["plans"])==set(PLANS) and all(t==mark for t in frozen["plans"].values())
        assert frozen["answers"]=={mark:expected}
    counts={}
    for name,plan in PLANS.items():
        meter=Counter()
        state=plan(w,meter)
        for j,(paths,(top,rows,mentions)) in enumerate(zip(events,gold,strict=True)):
            assert list(state.step(paths))==top
            validate(state,rows,top)
            assert [frame[0] for frame in state.queue]==events[max(0,j-w+1):j+1]
        assert meter["queue_write"]==len(events)
        assert meter["queue_delete"]==max(0,len(events)-w)
        assert meter["expired_mentions"]==sum(map(len,events[:max(0,len(events)-w)]))
        if plan is Guard3:
            assert meter["row_write"]+meter["row_delete"]==meter["input_mentions"]+meter["expired_mentions"]
        counts[name]=dict(meter)
    stats=dict(queries=len(events),mentions=sum(map(len,events)),with_expiry=max(0,len(events)-w),
               peak_files=max((len(r[1]) for r in gold),default=0),peak_occurrences=max((r[2] for r in gold),default=0),
               plans=counts)
    if append_reference is not None:
        stats["differs_from_append"]=sum(early!=all_paths for early,all_paths in zip(expected,append_reference,strict=True))
    return stats


def fixtures():
    # Two earliest winners vanish together. Both successors predate the new singleton.
    example=[(0,1,2),(3,4,5,6),(7,)]
    check=examine(example,2)
    assert check["plans"]["Guard3"]["full_scans"]==1
    assert [row[0] for row in oracle(example,2)]==[[0,1,2],[0,1,2],[7,3,4]]
    for w in (1,2,4,8):
        for history in ([(0,1),(1,2),(0,2),(7,1),(0,2),(1,2)],[(1,)]*7,
                        [tuple(range(n)) for n in (17,18,19,32,1,2,17,7,37)],
                        [(0,),(1,2,3),(3,2,1),(7,8),(0,),(1,2,3)]):
            examine(history,w)
    rng=Random(830415)
    for _ in range(240):
        histories=[tuple(rng.sample(range(21),rng.choice((1,2,3,4,5,8,17,19)))) for _ in range(rng.randrange(1,17))]
        examine(histories,rng.randrange(1,9))


def audit(cases,hashes):
    fixtures()
    sealed=load(HERE/"forecasts.json.gz")
    assert sealed["inputs"]==hashes and sealed["rows"].keys()==cases.keys()
    out={}
    for key,(panel,task,events) in cases.items():
        old=sealed["rows"][key]
        assert old["panel"]==panel and old["task"]==task
        no_expiry=[r[0] for r in oracle(events,max(1,len(events)))]
        windows={str(w):examine(events,w,old["windows"][str(w)],no_expiry) for w in WINDOWS}
        out[key]=dict(panel=panel,task=task,windows=windows)
    return out
