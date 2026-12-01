"""Live SQLite/TCP replay of complete graph views and server-side ranking at fixed revisions."""
import argparse
from collections import Counter, defaultdict, deque
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing,contextmanager
from hashlib import sha256
from pathlib import Path
import socket
import socketserver
import sqlite3
import struct
import sys
import tempfile
from threading import Thread

from codec import METHODS, OBJECTIVES, UNIT, Reader, adaptive, compress, expand, from_slots, nat, rankings

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"slots"))
from physical import PATHS, decode, independent_scores, initial, open_connection, read, write, write_event

PROTO="6285aa2a3ebb83f48ab685190869df5491b08129fc5a8ee2386bb0bda57dfb0b"
CODES=("row","column","pattern","adaptive","top")


def pack(data):
    return struct.pack(">I",len(data))+data


def receive(sock,first=False):
    def exact(n):
        buf=bytearray()
        while len(buf)<n:
            part=sock.recv(n-len(buf))
            if not part:
                if first and not buf and n==4:
                    return None
                raise EOFError("uncompleted frame")
            buf.extend(part)
        return bytes(buf)
    header=exact(4)
    if header is None:
        return None
    size=struct.unpack(">I",header)[0]
    assert 0<=size<=65536
    return header+exact(size)


def get_view(db,anchor):
    record=db.execute("SELECT body,mask FROM posting WHERE id=?",(anchor,)).fetchone()
    if not record:
        return {}
    ids=decode(record[0])
    active=[j for j in range(8) if record[1]&(1<<j)]
    assert len(active)==len(ids)
    sql="SELECT id,body FROM event WHERE id IN ("+",".join("?" for _ in ids)+")"
    values={i:decode(body) for i,body in db.execute(sql,ids)}
    cells=[[] for _ in range(8)]
    for age,j in zip(active,reversed(ids),strict=True):
        cells[age]=[i for i in values[j] if i!=anchor]
    return from_slots(cells)


def respond(db,req):
    cur=Reader(req[4:])
    method=CODES[cur.byte()]
    anchor=cur.number()-1
    view=get_view(db,anchor)
    if method=="top":
        objectives=cur.byte()
        assert 0<objectives<16
        pool=[i for i, in db.execute("SELECT id FROM catalog")]
        prior=Counter(i for b, in db.execute("SELECT body FROM recent") for i in decode(b))
        ranks=rankings(view,pool,prior,anchor)
        answer=bytearray()
        for ix,kind in enumerate(OBJECTIVES):
            if objectives&(1<<ix):
                top=ranks[kind]
                answer+=nat(len(top))+b"".join(nat(i) for i,_ in top)
        data=bytes(answer)
    else:
        data=adaptive(view) if method=="adaptive" else compress(view,method)
    cur.done()
    return pack(b"\x00"+data)


@contextmanager
def endpoint(path):
    errors=[]
    totals=Counter()
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                self.request.settimeout(30)
                self.request.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
                    while (req:=receive(self.request,True)) is not None:
                        res=respond(db,req)
                        self.request.sendall(res)
                        totals.update(req=len(req),res=len(res),calls=1)
            except Exception as exc:
                errors.append(repr(exc))
    with socketserver.TCPServer(("127.0.0.1",0),Handler) as server:
        server.timeout=30
        worker=Thread(target=server.handle_request)
        worker.start()
        try:
            with closing(socket.create_connection(server.server_address,timeout=30)) as client:
                client.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                def exchange(method,anchor,objectives=0):
                    body=bytes([CODES.index(method)])+nat(anchor+1)
                    if method in ("top","delta"):
                        body+=bytes([objectives])
                    req=pack(body)
                    client.sendall(req)
                    reply=receive(client)
                    assert reply[4]==0
                    return req,reply
                yield exchange,totals
        finally:
            worker.join(31)
            if worker.is_alive() or errors:
                raise RuntimeError([worker.is_alive(),errors])


def query(anchor,catalog,recent,queue,exchange):
    prior=Counter(i for event in recent for i in event)
    votes={kind:Counter() for kind in OBJECTIVES}
    slots=list(reversed(queue))
    for age,partners in enumerate(slots):
        n=len(partners)
        for i in partners:
            votes["count"][i]+=1
            votes["half"][i]+=1<<(7-age)
            votes["size"][i]+=UNIT//n
            votes["selection"][i]+=UNIT//(n*(n+1))
    gold={}
    for k,scores in votes.items():
        ids=sorted((i for i in catalog.values() if i!=anchor),key=lambda i:(-scores[i],-prior[i],i))[:8]
        gold[k]=[(i,scores[i]) for i in ids]
    expected=from_slots(slots)
    frames={}
    for method in CODES[:-1]:
        req,res=exchange(method,anchor)
        encoding=METHODS[res[5]] if method=="adaptive" else method
        decoded=expand(res[6:] if method=="adaptive" else res[5:],encoding)
        assert decoded==expected
        assert rankings(decoded,catalog.values(),prior,anchor)==gold
        frames[method]=[req.hex(),res.hex()]
    for group in (1,2,4,8,3,15):
        req,res=exchange("top",anchor,group)
        cur=Reader(res[5:])
        for ix,k in enumerate(OBJECTIVES):
            if (1<<ix)&group:
                assert [cur.number() for _ in range(cur.number())]==[i for i,_ in gold[k]]
        cur.done()
        frames[str(group)]=[req.hex(),res.hex()]
    return frames


def project(job):
    panel,repo,stream=job
    oracle={q["step"]:q for q in independent_scores(stream)["rows"]}
    observed=[]
    recent=deque(maxlen=32)
    histories=defaultdict(lambda:deque(maxlen=8))
    catalog={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".source-") as tmp:
        path=Path(tmp)/"source.sqlite"
        initial(path)
        with closing(open_connection(path)) as db,endpoint(path) as (exchange,ledger):
            for t,(_,raw) in enumerate(stream):
                if t in oracle:
                    spec=oracle[t]
                    anchor=catalog.get(spec["anchor"],-1)
                    frames=query(anchor,catalog,recent,histories.get(anchor,()),exchange)
                    observed.append(dict(step=t,anchor=anchor,frames=frames))
                names=raw if len(raw)<=64 else []
                with db:
                    write_event(db,catalog,t,names,"split")
                ids=[catalog[n] for n in names]
                for i in ids:
                    histories[i].append([j for j in ids if j!=i])
                recent.append(ids)
        sizes=Counter()
        for q in observed:
            for a,b in q["frames"].values():
                sizes.update(req=len(a)//2,res=len(b)//2,calls=1)
        assert ledger==sizes
    return (panel+"/"+repo,dict(queries=observed,bytes=dict(ledger)))


def summary(raw):
    panels=defaultdict(Counter)
    projects={}
    for src,case in raw["runs"].items():
        totals=Counter()
        for q in case["queries"]:
            totals["queries"]+=1
            frames=q["frames"]
            sizes={m:(len(v[0])+len(v[1]))//2 for m,v in frames.items()}
            for m in CODES[:-1]:
                totals[m]+=sizes[m]
            totals["per_query_min"]+=min(sizes[m] for m in METHODS)
            cm=METHODS[bytes.fromhex(frames["adaptive"][1])[5]]
            assert sizes["adaptive"]==min(sizes[k] for k in METHODS)+1
            totals["chose_"+cm]+=1
            for n in (1,2,4):
                totals[f"batch_{n}"]+=sizes[str((1<<n)-1)]
                totals[f"single_{n}"]+=sum(sizes[str(1<<j)] for j in range(n))
        projects[src]=dict(totals)
        panels[src.split("/")[0]].update(totals)
    return dict(panels=panels,projects=projects)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--fresh",action="store_true")
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    assert sha256((HERE/"PROTOCOL.md").read_bytes()).hexdigest()==PROTO
    tag="fresh" if args.fresh else "development"
    groups=("fresh",) if args.fresh else ("A","B","C")
    src={g:sha256(PATHS[g].read_bytes()).hexdigest() for g in groups}
    arc=HERE/(tag+"-frames.json.gz")
    stats=HERE/(tag+"-results.json")
    if args.verify:
        raw=read(arc)
        assert raw["sources"]==src and raw["protocol"]==PROTO
        assert summary(raw)==read(stats)
    else:
        jobs=[(g,r,events) for g in groups for r,events in read(PATHS[g]).items()]
        with ProcessPoolExecutor(max_workers=3) as pool:
            cases=dict(pool.map(project,jobs))
        raw=dict(protocol=PROTO,sources=src,runs=cases)
        write(arc,raw)
        write(stats,summary(raw))
    print(tag,summary(raw)["panels"])
