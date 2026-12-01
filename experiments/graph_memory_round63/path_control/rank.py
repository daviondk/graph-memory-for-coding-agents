"""Path similarity, history and within-path-block placebo; the actor reads only the pinned projection."""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from functools import lru_cache
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
DENSE = HERE.parent/"dense_transfer"
INPUT = DENSE/"inputs.json.gz"
PROTO = "89365a5e4d71496fd06685566fe03c491864ae9840f59d211573adb484d74744"
INPUT_SHA = "b0554ae4923ac8863d7b4ab7acd1910bf418dea329a5dbb73409d549ccc4a405"
METHODS = ("native","path","history","path_history","path_reassigned")
EXCLUDE = set("test tests spec specs src lib main __init__ init".split())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix==".gz" else data)


def write(path, obj):
    data = (json.dumps(obj,sort_keys=True,indent=None if path.suffix==".gz" else 2,
                       separators=(",",":") if path.suffix==".gz" else None)+"\n").encode()
    path.write_bytes(gzip.compress(data,mtime=0) if path.suffix==".gz" else data)


def tokens(component):
    separated = re.sub(r"(?<=[a-z0-9])(?=[A-Z])"," ",component)
    return tuple(word for word in re.findall("[a-z0-9]+",separated.lower()) if word not in EXCLUDE)


@lru_cache(maxsize=16384)
def parts(path):
    *dirs,name = path.split("/")
    stem = name.rsplit(".",1)[0] if "." in name else name
    components = tuple(t for component in dirs if (t:=tokens(component)))
    title = tokens(stem)
    return title, frozenset(title), components, frozenset(w for c in components for w in c)


def dice(a,b):
    return Fraction(2*len(a & b),len(a)+len(b)) if a or b else Fraction(0)


def shared_prefix(a,b):
    n = 0
    for x,y in zip(a,b):
        if x!=y:
            break
        n+=1
    return n


def similarity(left,right):
    stem_a, words_a, dirs_a, bag_a = parts(left)
    stem_b, words_b, dirs_b, bag_b = parts(right)
    return (int(bool(stem_a) and stem_a==stem_b),dice(words_a,words_b),
            shared_prefix(dirs_a[::-1],dirs_b[::-1]),dice(bag_a,bag_b),shared_prefix(dirs_a,dirs_b))


def votes(values, positive):
    return {i: Fraction(1,9 + sum(w>v for w in values.values())) if positive(v) else Fraction(0)
            for i,v in values.items()}


def build_row(q,row):
    paths=row["paths"]
    anchors=set(row["anchors"])
    source=list(range(len(paths)))
    assert len(set(paths))==len(source)==20
    frozen={i for i in source if paths[i] in anchors}
    mobile=[i for i in source if i not in frozen]
    zero=(0,0,0,0,0)
    scores={i:max((similarity(a,paths[i]) for a in anchors),default=zero) for i in mobile}
    raw={i:0 for i in mobile}
    for episode_list in row["events"]:
        for sha,size,indices in episode_list:
            assert len(sha)==40 and 2<=size<=20 and len(indices)==len(set(indices))
            for i in indices:
                raw[i]+=1
    groups=defaultdict(list)
    for i in mobile:
        groups[scores[i]].append(i)
    surrogate={}
    for group in groups.values():
        members=sorted(group,key=lambda i:(sha256((q+"\0"+paths[i]).encode()).digest(),i))
        for i,j in zip(members,members[1:]+members[:1]):
            surrogate[i]=raw[j]
    assert all(sorted(raw[i] for i in g)==sorted(surrogate[i] for i in g) for g in groups.values())
    path_vote=votes(scores,any)
    temporal_vote=votes(raw,bool)
    placebo_vote=votes(surrogate,bool)
    def order(signals):
        def key(i):
            return -sum((signal[i] for signal in signals),Fraction(1,9+i))
        ordered=iter(sorted(mobile,key=key))
        proposed=[i if i in frozen else next(ordered) for i in source]
        assert sorted(proposed)==source
        return proposed
    predictions=dict(native=source,path=order([path_vote]),history=order([temporal_vote]),
                     path_history=order([path_vote,temporal_vote]),path_reassigned=order([path_vote,placebo_vote]))
    if not anchors:
        assert all(p==source for p in predictions.values())
    evidence=dict(mobile=len(mobile),path_positive=sum(map(any,scores.values())),
                  history_positive=sum(map(bool,raw.values())),
                  nontrivial_blocks=sum(len(g)>1 for g in groups.values()),
                  exchangeable=sum(len(g) for g in groups.values() if len(g)>1),
                  assignments_changed=sum(raw[i]!=surrogate[i] for i in mobile))
    return predictions,evidence


def build():
    """Runtime file whitelist surrounds the read/search/rank stage, before any scoring."""
    permitted={INPUT.resolve(),(HERE/"PROTOCOL_RU.md").resolve()}
    accessed=set()
    active=[True]
    def guard(event,args):
        if active[0] and event=="open":
            filename=Path(args[0]).resolve()
            if filename not in permitted:
                raise RuntimeError(f"unregistered file access during prediction: {filename}")
            accessed.add(filename)
    sys.addaudithook(guard)
    try:
        assert digest(INPUT)==INPUT_SHA and digest(HERE/"PROTOCOL_RU.md")==PROTO
        data=read(INPUT)
        assert len(data)==287
        all_orders={}
        notes={}
        for q,row in data.items():
            projected={k:row[k] for k in ("paths","anchors","events")}
            all_orders[q],notes[q]=build_row(q,projected)
        assert accessed==permitted
    finally:
        active[0]=False
    return all_orders,notes,sorted(p.name for p in accessed)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    ranks,notes,opened=build()
    for name,obj in (("ranks.json.gz",ranks),("coverage.json.gz",notes)):
        if args.verify:
            assert read(HERE/name)==obj
        else:
            write(HERE/name,obj)
    seal={p:digest(HERE/p) for p in ("rank.py","ranks.json.gz","coverage.json.gz","PROTOCOL_RU.md")}
    seal.update(inputs=INPUT_SHA,files_read_during_prediction=opened,n=len(ranks),methods=list(METHODS))
    if args.verify:
        assert read(HERE/"seal.json")==seal
    else:
        write(HERE/"seal.json",seal)
    print("Predictions sealed:",len(ranks),"x",len(METHODS),"; read whitelist:",opened)
