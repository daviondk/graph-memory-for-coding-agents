"""Adaptive width over a byte-counted cache. Only paid responses and confirmed appends reach Client."""
from collections import Counter
from contextlib import closing,contextmanager
from heapq import nlargest
from pathlib import Path
import socket
import socketserver
import sqlite3
import sys
from threading import Thread
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
R61=HERE.parents[1]/"graph_memory_round61"
sys.path.insert(0,str(R61/"frontier_cache"))
from certificates import record,parse
from run_cache import BlockStore,prepare,frontier_rpc
from frontier_rpc import frame,vint,receive,decode,best,Cursor,Seal
from lazy_reader import Cache,POST,entry_size

W=(8,12,16)
ARMS=("fixed8","fixed12","fixed16","padded8","adaptive")
OPCODE=5


class Client:
    def __init__(self,cap,mode):
        self.cap=cap
        self.mode=mode
        self.header=mode in ("padded8","adaptive")
        self.cache=Cache(cap)

    def decode(self,blob):
        width=blob[0] if self.header else int(self.mode[5:])
        return (width,*parse("lexicographic",blob[int(self.header):]))

    def save(self,f,width,scores,base,extra,refresh):
        blob=record("lexicographic",scores,base,extra)
        if self.header:
            blob=bytes([width])+blob
        self.cache.put((POST,f),blob,refresh=refresh)

    def update(self,files):
        for f in files:
            blob=self.cache.items.get((POST,f))
            if blob is None:
                continue
            width,scores,b,extra=self.decode(blob)
            for x in files:
                if x==f:
                    continue
                if x in scores or b==0:
                    scores[x]=scores.get(x,0)+1
                else:
                    extra[x]=extra.get(x,0)+1
            self.save(f,width,scores,b,extra,False)

    def select(self,old,charge):
        if self.mode!="adaptive":
            return (8 if self.mode=="padded8" else int(self.mode[5:])), "fixed"
        if not old:
            return 8,"cold"
        if 4*charge>self.cap or (8*self.cache.size>=7*self.cap and 8*charge>self.cap):
            return 8,"pressure"
        return (12 if old==8 else 16),"grow" if old<16 else "hold"

    def query(self,f,tie,prior,fetch):
        packet=self.cache.get((POST,f))
        pre=self.cache.size
        old,charge=0,0
        why="absent"
        if packet is not None:
            charge=entry_size((POST,f),packet)
            old,s,b,extra=self.decode(packet)
            upper=b+max(extra.values(),default=0)
            kth=nlargest(8,s.values())[-1] if len(s)>=8 else 0
            rank=best(s,f,tie,prior)
            if upper==0 or kth>upper:
                return rank,["local",0,None,pre,charge,old,"",""]
            if kth==upper and kth>b:
                z=rank[-1][0]
                if all((tie[x],-x)<(tie[z],-z) for x,n in extra.items() if b+n==kth):
                    return rank,["local_tie",0,None,pre,charge,old,"",""]
            why="bound"
        chosen,signal=self.select(old,charge)
        ranks,scores,req,res=fetch(f,tie,prior,chosen)
        b=0 if len(scores)<chosen else min(scores.values())-1
        self.save(f,chosen,scores,b,{},True)
        return ranks,[why,chosen,signal,pre,charge,old,req.hex(),res.hex()]


@contextmanager
def endpoint(path):
    client_ledger,server_ledger=Seal(),Seal()
    work=[]
    errors=[]
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                self.request.settimeout(20)
                self.request.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
                    db.execute("PRAGMA query_only=ON")
                    while (req:=receive(self.request,eof=True)) is not None:
                        assert req[4]==OPCODE and req[-1] in W
                        cur=Cursor(req[5:-1])
                        f=cur.number()
                        cur.done()
                        # A single server thread in this process, no concurrent query handlers.
                        with patch.object(frontier_rpc,"K",req[-1]):
                            res,stats=frontier_rpc.answer(db,frame(bytes([4])+vint(f)))
                        self.request.sendall(res)
                        server_ledger.register(req,res)
                        work.append(stats)
            except BaseException as e:
                errors.append(repr(e))
    with socketserver.TCPServer(("127.0.0.1",0),Handler) as server:
        server.timeout=20
        worker=Thread(target=server.handle_request)
        worker.start()
        try:
            with closing(socket.create_connection(server.server_address,timeout=20)) as client:
                client.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                def query(f,tie,prior,width):
                    req=frame(bytes([OPCODE])+vint(f+1)+bytes([width]))
                    client.sendall(req)
                    res=receive(client)
                    scores,_=decode(res)
                    client_ledger.register(req,res)
                    return best(scores,f,tie,prior),scores,req,res
                yield query,work,client_ledger
        finally:
            worker.join(21)
            if worker.is_alive() or errors:
                raise RuntimeError((worker.is_alive(),errors))
            assert client_ledger.seal()==server_ledger.seal()
