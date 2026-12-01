"""One-round, exact candidate-score lookup in a dynamically updated co-change graph."""
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path
import socket
import socketserver
import sqlite3
import sys
from threading import Thread

R61 = Path(__file__).resolve().parents[2] / "graph_memory_round61"
sys.path.insert(0,str(R61/"frontier_buffer"))
from run_buffer import Buffered, frontier_rpc
from certificates import POST, best, parse
from frontier_rpc import FRONTIER, Cursor, Seal, decode, frame, gaps, receive, unpack, vint

POINT = 5


def query_scores(db, anchor, rivals):
    """No new server-side index. Intersection is sufficient for the co-change score."""
    files = [anchor, *rivals]
    postings = {}
    cost = Counter(point_targets=len(rivals))
    for pos in range(0,len(files),400):
        keys = files[pos:pos+400]
        stmt = "SELECT f,js FROM posting WHERE f IN ("+",".join("?" for _ in keys)+")"
        cost["posting_calls"] += 1
        for f, data in db.execute(stmt,keys):
            postings[f] = set(unpack(data))
            cost.update(posting_rows=1, posting_bytes=len(data))
    anchor_events = postings.get(anchor,set())
    return [len(anchor_events.intersection(postings.get(i,()))) for i in rivals], cost


def answer(db, packet):
    if packet[4]==FRONTIER:
        return frontier_rpc.answer(db,packet)
    assert packet[4]==POINT
    cur = Cursor(packet[5:])
    anchor = cur.number()-1
    n = cur.number()
    rivals = []
    last = -1
    for _ in range(n):
        last += cur.number()+1
        rivals.append(last)
    cur.done()
    assert rivals and anchor not in rivals
    counts, work = query_scores(db,anchor,rivals)
    return frame(bytes([0])+b"".join(vint(v) for v in counts)), work


@contextmanager
def endpoint(path):
    sent, received = Seal(), Seal()
    resources, errors = [], []
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                self.request.settimeout(30)
                self.request.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
                    db.execute("PRAGMA query_only=ON")
                    while (request:=receive(self.request,eof=True)) is not None:
                        response, cost = answer(db,request)
                        self.request.sendall(response)
                        received.register(request,response)
                        resources.append(dict(cost))
            except Exception as exc:
                errors.append(repr(exc))
    with socketserver.TCPServer(("127.0.0.1",0),Handler) as server:
        server.timeout=30
        worker=Thread(target=server.handle_request)
        worker.start()
        try:
            with closing(socket.create_connection(server.server_address,timeout=30)) as client:
                client.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                def exchange(req):
                    client.sendall(req)
                    reply=receive(client)
                    assert reply[4]==0
                    sent.register(req,reply)
                    return reply
                yield exchange,sent,resources
        finally:
            worker.join(31)
            if worker.is_alive() or errors:
                raise RuntimeError((worker.is_alive(),errors))
            assert sent.seal()==received.seal()


def competitors(scores, base, extra, anchor, tie, prior):
    ranked=best(scores,anchor,tie,prior)
    if base==0:
        return ranked,[]
    assert len(ranked)==8
    last, cutoff=ranked[-1]
    assert cutoff>base
    boundary=(cutoff,tie[last],-last)
    threats=sorted(i for i,delta in extra.items() if (base+delta,tie[i],-i)>boundary)
    return ranked,threats


class Partial(Buffered):
    def __init__(self, budget, algorithm, width):
        super().__init__(budget,"lexicographic",width)
        self.algorithm=algorithm

    def unpack_entry(self,data):
        return (*parse(self.method,data),None)

    def store_entry(self,anchor,scores,base,extra,mark,refresh):
        self.put(anchor,scores,base,extra,refresh=refresh)

    def frontier_mark(self,tie):
        return None

    def select_rivals(self,scores,base,extra,anchor,tie,prior):
        return competitors(scores,base,extra,anchor,tie,prior)

    def query(self, anchor, tie, prior, exchange):
        data=self.cache.get((POST,anchor))
        if data is not None:
            scores,base,extra,mark=self.unpack_entry(data)
            ranked,threats=self.select_rivals(scores,base,extra,anchor,tie,prior)
            if not threats:
                return ranked,"local",b"",b""
            if self.algorithm!="frontier":
                ids=sorted(extra) if self.algorithm=="all_touched" else threats
                req=frame(bytes([POINT])+vint(anchor+1)+vint(len(ids))+gaps(ids))
                res=exchange(req)
                cur=Cursor(res[5:])
                for i in ids:
                    value=cur.number()
                    # The count of new observed co-changes is a lower bound as well.
                    delta=extra.pop(i)
                    assert delta<=value<=base+delta
                    scores[i]=value
                cur.done()
                if self.algorithm!="one_query":
                    # Preserve the admitted bound; newly confirmed candidates are promoted.
                    self.store_entry(anchor,scores,base,extra,mark,refresh=False)
                return best(scores,anchor,tie,prior),"point",req,res
        req=frame(bytes([FRONTIER])+vint(anchor+1))
        res=exchange(req)
        scores,_=decode(res)
        self.store_entry(anchor,scores,0,{},self.frontier_mark(tie),refresh=True)
        return best(scores,anchor,tie,prior),"miss" if data is None else "refill",req,res
