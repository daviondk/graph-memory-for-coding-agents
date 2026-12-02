"""Two-process SQLite transport for the unmodified R86 predicate protocol."""
from contextlib import contextmanager
import hashlib
import importlib.util
import multiprocessing as mp
from pathlib import Path
import socket
import struct
import sys
import time

HERE = Path(__file__).resolve().parent
PUSH = HERE.parent / "pushdown"
sys.path.insert(0, str(PUSH))
# The R85 implementation itself imports a different module named "study".
spec = importlib.util.spec_from_file_location("pushdown_study86", PUSH / "study.py")
study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)
from routes import previous
from wire import Archive

R85 = HERE.parents[1] / "graph_memory_round85"
sys.path.insert(0, str(R85 / "rpc"))
from transport import ACK, WIDTH, receive, require, send


def digest(frames):
    h = hashlib.sha256()
    for req, res in frames:
        for msg in (req, res):
            h.update(struct.pack(">I", len(msg)))
            h.update(msg)
    return h.hexdigest()


class Remote:
    def __init__(self, sock):
        self.socket = sock
        self.frames = []
        self.query_ns = []

    def call(self, msg):
        send(self.socket, msg)
        answer = receive(self.socket)
        self.frames.append((msg, answer))
        return answer

    def begin(self, delay):
        require(self.call(b"B"+bytes([delay])) == ACK, "fresh archive ACK")

    def write(self, words):
        packet = b"W" + WIDTH.pack(len(words)) + previous.raw(words)
        require(self.call(packet) == ACK, "write ACK")

    def exchange(self, predicate):
        start = time.perf_counter_ns()
        response = self.call(b"Q" + predicate)
        self.query_ns.append(time.perf_counter_ns() - start)
        require(response[:1] == b"R", "result frame marker")
        return response[1:]

    def end(self):
        require(self.call(b"E") == ACK, "close ACK")


def serve(out):
    db = None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(45)
        out.send(listener.getsockname())
        sock, _ = listener.accept()
        with sock:
            sock.settimeout(60)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            while True:
                msg = receive(sock)
                op = msg[:1]
                if op == b"X":
                    require(db is None and len(msg) == 1, "shutdown while session active")
                    send(sock, ACK)
                    break
                if op == b"B":
                    require(db is None and len(msg) == 2 and msg[1] in (0,4), "begin framing")
                    delay = msg[1]
                    db = Archive()
                    frames, sleeps, index = [], [], 0
                    answer = ACK
                elif op == b"W":
                    require(db is not None, "upload without archive")
                    width = WIDTH.unpack_from(msg, 1)[0]
                    require(len(msg) == 3 + (width*52+7)//8, "upload length")
                    db.write(index, previous.unraw(msg[3:], width), [])
                    index += 1
                    answer = ACK
                elif op == b"Q":
                    require(db is not None, "query without archive")
                    answer = b"R" + db.exchange(msg[1:])
                    wait = 0
                    if delay:
                        t = time.perf_counter_ns()
                        time.sleep(delay / 1000)
                        wait = time.perf_counter_ns() - t
                    sleeps.append(wait)
                elif op == b"E":
                    require(db is not None and len(msg) == 1, "end framing")
                    selects = db.metrics["selects"]
                    db.db.close()
                    db = None
                    answer = ACK
                else:
                    raise ValueError(f"unknown frame: {op}")
                send(sock, answer)
                frames.append((msg,answer))
                if op == b"E":
                    out.send((selects, sleeps, digest(frames), index))
    out.close()


@contextmanager
def connection():
    ctx = mp.get_context("spawn")
    inbox, out = ctx.Pipe(duplex=False)
    child = ctx.Process(target=serve, args=(out,))
    child.start()
    out.close()
    sock = None
    try:
        require(inbox.poll(45), "server failed to start")
        sock = socket.create_connection(inbox.recv(), timeout=60)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        yield sock, inbox, child.pid
        send(sock,b"X")
        require(receive(sock) == ACK, "shutdown ACK")
    finally:
        if sock is not None:
            sock.close()
        child.join(5)
        if child.is_alive():
            child.terminate()
            child.join()
        inbox.close()
    require(child.exitcode == 0, "server did not stop cleanly")
