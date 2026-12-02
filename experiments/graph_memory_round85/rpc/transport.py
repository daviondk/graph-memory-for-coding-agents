"""Length-prefixed loopback archive. The server owns its SQLite connection and writer."""
from collections import Counter
import socket
import struct
import time

HEADER=struct.Struct(">I")
ROW=struct.Struct(">8sI")
COUNT=struct.Struct(">I")
WIDTH=struct.Struct(">H")
ACK=b"A"

def require(cond,detail):
    if not cond:
        raise ValueError(detail)

def exactly(sock,n):
    if not n:
        return b""
    value=sock.recv(n)
    if len(value)==n:
        return value
    buf=bytearray(value)
    while len(buf)<n:
        chunk=sock.recv(n-len(buf))
        if not chunk:
            raise EOFError("loopback peer closed")
        buf.extend(chunk)
    return bytes(buf)

def receive(sock):
    n=HEADER.unpack(exactly(sock,4))[0]
    require(0<n<(1<<24),"bad frame size")
    return exactly(sock,n)

def send(sock,msg):
    data=HEADER.pack(len(msg))+msg
    sock.sendall(data)
    return len(data)

def response(rows):
    chunks=[b"R",COUNT.pack(len(rows))]
    for source,body in rows:
        chunks.extend((ROW.pack(source,len(body)),body))
    return b"".join(chunks)

def decode(msg):
    require(msg[:1]==b"R","expected result")
    n=COUNT.unpack_from(msg,1)[0]
    pos=5
    rows=[]
    for _ in range(n):
        k,sz=ROW.unpack_from(msg,pos)
        pos+=ROW.size
        rows.append((k,msg[pos:pos+sz]))
        pos+=sz
    require(pos==len(msg),"truncated result")
    return rows

def note(stats,op,tx,rx):
    row=stats.setdefault(op,[0,0,0])
    row[0]+=1
    row[1]+=tx
    row[2]+=rx

class Remote:
    def __init__(self,sock):
        self.socket=sock
        self.wire={}
        self.query_ns=[]
    def exchange(self,body):
        tx=send(self.socket,body)
        answer=receive(self.socket)
        note(self.wire,chr(body[0]),tx,len(answer)+4)
        return answer
    def begin(self,mode,delay):
        require(self.exchange(b"B"+bytes((int(mode=="Fused"),delay)))==ACK,"reset ACK")
    def write(self,words):
        from routes import previous
        require(self.exchange(b"W"+WIDTH.pack(len(words))+previous.raw(words))==ACK,"write ACK")
    def query(self,q):
        start=time.perf_counter_ns()
        rows=decode(self.exchange(b"Q"+q.to_bytes(7,"big")))
        self.query_ns.append(time.perf_counter_ns()-start)
        return rows
    def end(self):
        require(self.exchange(b"E")==ACK,"end ACK")

def serve(pipe):
    import boot
    from routes import Client,previous
    from server import Server
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen(1)
        listener.settimeout(45)
        pipe.send(listener.getsockname())
        sock,_=listener.accept()
        db=None
        with sock:
            sock.settimeout(60)
            sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            while True:
                msg=receive(sock)
                op=chr(msg[0])
                if op=="X":
                    require(db is None and len(msg)==1,"shutdown during session")
                    send(sock,ACK)
                    break
                if op=="B":
                    require(db is None and len(msg)==3 and msg[1] in (0,1) and msg[2] in (0,4),"bad begin")
                    mode="Fused" if msg[1] else "PlusByte"
                    delay=msg[2]
                    db=Server(mode)
                    writer=Client(mode)
                    index=0
                    traffic={}
                    sleeps=[]
                    row_count=blob_count=0
                    answer=ACK
                elif op=="W":
                    require(db is not None,"write before reset")
                    width=WIDTH.unpack_from(msg,1)[0]
                    require(len(msg)==3+(width*52+7)//8,"bad write")
                    words=previous.unraw(msg[3:],width)
                    db.write(index,words,writer.write(words,replies=True))
                    index+=1
                    answer=ACK
                elif op=="Q":
                    require(db is not None and len(msg)==8 and msg[1]<=15,"bad query")
                    rows=db.query(int.from_bytes(msg[1:],"big"))
                    answer=response(rows)
                    row_count+=len(rows)
                    blob_count+=sum(len(body) for _,body in rows)
                    if delay:
                        t=time.perf_counter_ns()
                        time.sleep(delay/1000)
                        paused=time.perf_counter_ns()-t
                    else:
                        paused=0
                    sleeps.append(paused)
                elif op=="E":
                    require(db is not None and len(msg)==1,"bad end")
                    selects=db.metrics.get("selects",0)
                    db.db.close()
                    db=writer=None
                    answer=ACK
                else:
                    raise ValueError("unknown opcode")
                sent=send(sock,answer)
                # Record receipts as client outbound / inbound on both peers.
                note(traffic,op,len(msg)+4,sent)
                if op=="E":
                    pipe.send(dict(wire=traffic,selects=selects,rows=row_count,blob=blob_count,sleeps=sleeps,writes=index))
    pipe.close()

