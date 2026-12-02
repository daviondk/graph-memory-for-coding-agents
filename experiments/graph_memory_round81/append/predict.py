"""Freeze compressed-view decisions before checking full post-append rankings."""
import argparse
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"protect"))
from study import fetch, windows

METHODS = ("Scalar","Heavy1","Heavy2","Hash2","Full")


def varints(numbers):
    out = bytearray()
    for n in numbers:
        assert isinstance(n,int) and n >= 0
        while n >= 128:
            out.append((n & 127) | 128)
            n >>= 7
        out.append(n)
    return bytes(out)


def unpack(blob):
    numbers, value, shift = [], 0, 0
    for byte in blob:
        value |= (byte & 127) << shift
        if byte & 128:
            shift += 7
        else:
            numbers.append(value)
            value = shift = 0
    assert shift == 0
    return iter(numbers)


def archive(events):
    if not events:
        return b""
    nums = [len(events)]
    for i,(width,paths) in events:
        nums.extend((i, width, len(paths), *paths))
    return varints(nums)


def open_archive(blob):
    if not blob:
        return []
    it = unpack(blob)
    events = []
    for _ in range(next(it)):
        i, width, n = next(it), next(it), next(it)
        events.append((i,(width,[next(it) for _ in range(n)])))
    assert next(it,None) is None
    return events


def totals(events):
    d = {}
    for i,(width,paths) in events:
        for pos,p in enumerate(paths):
            value = d.get(p,(0,(),))[0] + Fraction(1,width)
            d[p] = value, (i,-pos)
    return d


def write_summary(removed, method):
    if not removed:
        return b""
    if method == "Hash2":
        ids = sorted(removed, key=lambda p: sha256(str(p).encode("ascii")).digest())[:2]
    else:
        limit = {"Heavy1":1,"Heavy2":2,"Scalar":0,"Full":len(removed)}[method]
        ids = sorted(removed,key=lambda p:(-removed[p][0],p))[:limit]
    picked = set(ids)
    tail = max((value for p,(value,_) in removed.items() if p not in picked),default=Fraction(0))
    header = [len(ids),tail.numerator,tail.denominator]
    for p in ids:
        value,(i,negpos) = removed[p]
        header.extend((p,value.numerator,value.denominator,i,-negpos))
    return varints(header)


def read_summary(blob):
    if not blob:
        return {},Fraction(0)
    it = unpack(blob)
    n = next(it)
    tail = Fraction(next(it),next(it))
    exact = {}
    for _ in range(n):
        p = next(it)
        exact[p] = Fraction(next(it),next(it)),(next(it),-next(it))
    assert next(it,None) is None
    return exact,tail


def top(scores):
    return sorted(scores,key=scores.get,reverse=True)[:3]


def query(live, blob):
    known, tail = read_summary(blob)
    low = live.copy()
    for p,(v,tag) in known.items():
        current, previous = low.get(p,(0,(-1,0)))
        low[p] = current+v, max(previous,tag)
    selected = top(low)
    if not tail:
        return selected, True
    bounds = [score + (0 if p in known else tail) for p,(score,_) in low.items() if p not in selected]
    # The unseen outside candidate also has at most tail votes.
    can_answer = len(selected)==3 and min(low[p][0] for p in selected) > max([tail,*bounds])
    return selected, can_answer


def transitions():
    frozen = fetch(HERE.parent/"protect/shortlist/answers.json.gz")
    for run in ("3","4"):
        prior = {}
        for w in windows(run):
            sid = w["session"]
            if sid in prior:
                old = prior[sid]
                assert old["stop"]+1 == w["stop"] and old["events"] == w["events"][:-1]
                old_uid = f'{run}-{sid}-{old["stop"]}'
                mask = frozen[old_uid]["set"]["mask"]
                retained = old["blocks"][-1]
                for g,group in enumerate(old["blocks"][:-1]):
                    if mask & (1<<g):
                        retained |= group
                past = list(enumerate(old["events"]))
                saved = [(i,e) for i,e in past if retained & (1<<i)]
                omitted = [(i,e) for i,e in past if not retained & (1<<i)]
                # Build all headers using only the prefix.
                removed = totals(omitted)
                headers = {m:write_summary(removed,m) for m in METHODS}
                yield old_uid,run,w["task"],saved,omitted,headers,(len(past),w["events"][-1])
            prior[sid] = w


def predict():
    out = {}
    for uid,run,task,saved,omitted,headers,observation in transitions():
        live = totals([*saved,observation])
        archived = archive(omitted)
        assert open_archive(archived)==omitted
        results = {}
        for m in METHODS:
            tentative, certain = query(live, headers[m])
            results[m] = dict(tentative=tentative, read=not certain, header=len(headers[m]))
        out[uid] = dict(run=run,task=task,omitted_bytes=len(archived), naive=top(live), arms=results)
    return out


def save(name, value, verify):
    path = HERE/name
    if verify:
        assert fetch(path) == value, name
    else:
        raw = (json.dumps(value,separators=(",",":"),sort_keys=True)+"\n").encode()
        with path.open("xb") as file:
            file.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    outputs=predict()
    save("predictions.json.gz",outputs,args.verify)
    print(len(outputs),sha256((HERE/"predictions.json.gz").read_bytes()).hexdigest())
