"""Replay a bounded snapshot at every Read start and freeze choices before scoring."""
import argparse
from collections import Counter, defaultdict, deque
import gzip
from hashlib import sha256
import json
from pathlib import Path
from struct import Struct

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
SOURCES = {"3": EXP/"graph_memory_round71/next_read_external",
           "4": EXP/"graph_memory_round71/next_read_replication"}
ARMS = ("Reopened", "FreshGate", "RecentOverlap", "LastQuery", "MRU", "FreqRec", "LastError")
MISSING = 2**64 - 1
QUERY, RECEIPT = Struct("<IIB16Q"), Struct("<IIQQ")
WIRE_BYTES = 8 * (QUERY.size + RECEIPT.size)
assert WIRE_BYTES == 1288


def load(path):
    b = path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix == ".gz" else b)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def store(path, value, verify):
    raw = (json.dumps(value, separators=(",",":"), sort_keys=True) + "\n").encode()
    if verify:
        stored = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        assert stored == raw, path
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if path.suffix == ".gz" else raw)


def pack(search, reads):
    rows = []
    for start,end,paths in search:
        paths = paths[:16]
        rows.append(QUERY.pack(start,end,len(paths),*paths,*([MISSING]*(16-len(paths)))))
    rows += [QUERY.pack(0,0,0,*([MISSING]*16))] * (8-len(rows))
    receipts = [RECEIPT.pack(a,b,p,head) for a,b,p,head in reads]
    return b"".join(rows+receipts+[RECEIPT.pack(0,0,MISSING,MISSING)]*(8-len(receipts)))


def unpack(blob):
    assert len(blob) == WIRE_BYTES
    k = QUERY.size * 8
    searches = [(a,b,paths[:n]) for a,b,n,*paths in QUERY.iter_unpack(blob[:k]) if n]
    reads = [(a,b,p,h) for a,b,p,h in RECEIPT.iter_unpack(blob[k:]) if p != MISSING]
    return searches, reads


def propose(blob):
    """Every arm projects one column of this same computation."""
    searches, reads = unpack(blob)
    order = list(dict.fromkeys([p for _,_,paths in reversed(searches) for p in paths]
                               + [p for _,_,p,_ in reversed(reads)]))
    last = order[0] if order else None
    recent = reads[-1][2] if reads else last
    search_start, search_end, current = searches[-1] if searches else (0,0,[])
    fresh = bool(current) and (not reads or search_end > reads[-1][1])
    gate = last if fresh else recent
    past = [(end,p) for _,end,p,_ in reads if fresh and end < search_start and p in current]
    eligible = Counter(p for _,p in past)
    choice = gate
    if past:
        latest = {p:end for end,p in past}
        choice = max(eligible, key=lambda p:(eligible[p],latest[p],-current.index(p)))
    overlap = past[-1][1] if past else gate
    counts = Counter()
    tags = {}
    for _,end,paths in searches:
        for i,p in enumerate(paths):
            counts[p] += 1
            tags[p] = max((end,-i), tags.get(p,(-1,0)))
    for _,end,p,_ in reads:
        counts[p] += 1
        tags[p] = max((end,0),tags.get(p,(-1,0)))
    freq = max(order,key=lambda p:(counts[p],tags[p])) if order else None
    error = recent if reads and reads[-1][3] not in (MISSING,recent) else last
    first = [choice,gate,overlap,last,recent,freq,error]
    return dict(order=order, first=first, fresh=fresh, supported=bool(past))


def rank(first, order):
    return [] if first is None else list(dict.fromkeys([first, *order]))[:3]


def strict_prefix(ep, t):
    search = [(s,e,ps) for s,e,_,ps in ep["search"] if e<t]
    search.sort(key=lambda x:x[1])
    prev = sorted(((s,e,p) for s,e,ok,p in ep["reads"] if ok and e is not None and e<t
                   and p is not None),key=lambda x:x[1])
    recent = [(s,e,p,next((ps[0] for _,stop,ps in reversed(search) if stop<s),MISSING))
              for s,e,p in prev[-8:]]
    return search[-8:], recent


def independent(searches, reads):
    searches = [(a,b,ps[:16]) for a,b,ps in searches]
    search_paths = [(index,-pos,p) for index,(_,_,ps) in enumerate(searches)
                    for pos,p in enumerate(ps)]
    order = list(dict.fromkeys([p for _,_,p in sorted(search_paths,reverse=True)]
                               + [p for _,_,p,_ in reversed(reads)]))
    empty = None if not order else order[0]
    mru = reads[-1][2] if reads else empty
    head = searches[-1][2][0] if searches else empty
    fresh = bool(searches) and (not reads or searches[-1][1]>reads[-1][1])
    gate = head if fresh else mru
    support = []
    if fresh:
        for i,p in enumerate(searches[-1][2]):
            rec = [b for _,b,q,_ in reads if p==q and b<searches[-1][0]]
            if rec:
                support.append((len(rec),max(rec),-i,p))
    choice = max(support)[-1] if support else gate
    overlap = max(support,key=lambda x:x[1:])[-1] if support else gate
    def key(p):
        hits = [(b,-ps.index(p)) for _,b,ps in searches if p in ps]
        hits.extend((b,0) for _,b,q,_ in reads if q==p)
        return len(hits),max(hits),-order.index(p)
    freq = max(order,key=key) if order else None
    error = mru if reads and reads[-1][3]!=MISSING and reads[-1][3]!=mru else head
    return dict(order=order,first=[choice,gate,overlap,head,mru,freq,error],
                fresh=fresh,supported=bool(support))


def stream(ep):
    events = [(s,0,"start",s) for s,_,_,_ in ep["reads"]]
    events += [(e,1,"search",(s,e,ps)) for s,e,_,ps in ep["search"]]
    events += [(e,1,"receipt",(s,e,p if ok else None))
               for s,e,ok,p in ep["reads"] if e is not None]
    qs,rs = deque(maxlen=8),deque(maxlen=8)
    pending = {}
    for t,_,kind,value in sorted(events):
        if kind == "search":
            s,e,ps = value
            qs.append((s,e,ps[:16]))
        elif kind == "receipt":
            s,e,p = value
            previous = pending.pop(s)
            if p is not None:
                rs.append((s,e,p,previous))
        else:
            blob = pack(qs,rs)
            pending[t] = qs[-1][2][0] if qs else MISSING
            yield t,blob,len(pending)


def fixture():
    before = dict(reads=[[4,7,True,21],[8,11,True,99],[12,14,True,17]],
                  search=[[0,1,"x",[77,21]],[9,12,"x",[99,21]]])
    after = {**before, "reads":[[4,7,True,21],[8,11,True,99],[12,14,True,88]]}
    old = {t:blob for t,blob,_ in stream(before)}
    new = {t:blob for t,blob,_ in stream(after)}
    assert old == new
    # A search ending at this exact start and any in-flight call are invisible.
    q, read = unpack(old[12])
    assert q[-1][2] == [77,21] and len(read) == 2
    long = pack([(1,3,list(range(35)))],[])
    assert len(long)==WIRE_BYTES and propose(long)["order"]==list(range(16))
    q = [(1,2,[20,10]),(9,11,[30,31,20,10,99])]
    r = [(3,4,10,20),(5,6,10,20),(7,8,20,20),(9,10,99,20)]
    out = propose(pack(q,r))
    assert out["first"][:3] == [10,30,20]  # 99 returned after the latest search began.


def forecast(verify):
    fixture()
    output = {"methods":ARMS, "runs":{}}
    sources = []
    for run,base in SOURCES.items():
        episodes = base/"episodes.json.gz"
        receipt = base/"source.json"
        assert digest(episodes) == load(receipt)["files"][episodes.name]
        sources.extend((episodes,receipt))
        panel = {}
        for sid,ep in sorted(load(episodes).items()):
            ids, rows = {}, []
            def index(p):
                if p is None:
                    return -1
                if p not in ids:
                    ids[p] = len(ids)
                return ids[p]
            for t,blob,pending in stream(ep):
                sq,sr = strict_prefix(ep,t)
                assert pack(sq,sr) == blob
                result = propose(blob)
                assert independent(sq,sr) == result
                pool = result["order"]
                rows.append([t,sha256(blob).hexdigest()[:24],len(pool), int(result["fresh"]),
                             int(result["supported"]), [index(p) for p in pool[:3]],
                             [index(p) for p in result["first"]],pending])
                assert all(len(rank(p,pool)) == min(3,len(pool)) for p in result["first"])
            panel[sid] = {"ids":list(ids), "rows":rows}
        output["runs"][run] = panel
    predictions = HERE/"predictions.json.gz"
    store(predictions,output,verify)
    files = [*sources,HERE/"PROTOCOL_RU.md",HERE/"predict.py",predictions]
    store(HERE/"seal.json",{p.relative_to(EXP).as_posix():digest(p) for p in files},verify)
    print({k:sum(len(v["rows"]) for v in sessions.values()) for k,sessions in output["runs"].items()})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    forecast(cli.parse_args().verify)
