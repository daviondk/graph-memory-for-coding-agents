"""Stateless exact score-frontier RPC; both endpoints seal the whole binary transcript."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from heapq import nlargest
from pathlib import Path
import socket
import socketserver
import sqlite3
import sys
from threading import Thread

R60 = Path(__file__).resolve().parents[2] / "graph_memory_round60"
sys.path.insert(0, str(R60 / "wire"))
from run_wire import rank_service
from rank_rpc import Cursor, Seal, best, frame, receive, unpack, vint

FRONTIER = 4
K = 8


def gaps(ids):
    previous = -1
    out = bytearray()
    for i in ids:
        out.extend(vint(i - previous - 1))
        previous = i
    return bytes(out)


def group_ids(ids):
    sparse = vint(2 * len(ids)) + gaps(ids)
    span = (ids[-1] - ids[0]) // 8 + 1
    dense_header = vint(2 * len(ids) + 1) + vint(ids[0]) + vint(span)
    if len(dense_header) + span >= len(sparse):
        return sparse
    bits = bytearray(span)
    for i in ids:
        j = i - ids[0]
        bits[j // 8] |= 1 << (j % 8)
    return dense_header + bits


def encode(scores):
    ordered = sorted(scores)
    flat = bytearray(vint(2 * len(scores)))
    previous = -1
    groups = defaultdict(list)
    for i in ordered:
        flat.extend(vint(i - previous - 1))
        flat.extend(vint(scores[i]))
        groups[scores[i]].append(i)
        previous = i
    grouped = bytearray(vint(2 * len(groups) + 1))
    previous = 0
    for value, ids in sorted(groups.items()):
        grouped.extend(vint(value - previous - 1))
        grouped.extend(group_ids(ids))
        previous = value
    return bytes(flat if len(flat) <= len(grouped) else grouped)


def decode(packet):
    assert packet[4] == 0
    c = Cursor(packet[5:])
    header = c.number()
    result = {}
    if header % 2:
        score = 0
        for _ in range(header // 2):
            score += c.number() + 1
            shape = c.number()
            if shape % 2:
                start = c.number()
                bits = c.blob()
                ids = [start + 8 * n + b for n, val in enumerate(bits) for b in range(8) if val & (1 << b)]
                assert len(ids) == shape // 2
            else:
                ids = []
                index = -1
                for _ in range(shape // 2):
                    index += c.number() + 1
                    ids.append(index)
            for i in ids:
                assert i not in result
                result[i] = score
    else:
        index = -1
        for _ in range(header // 2):
            index += c.number() + 1
            result[index] = c.number()
            assert result[index] > 0
    c.done()
    return result, "group" if header % 2 else "flat"


def answer(db, packet):
    assert packet[4] == FRONTIER
    cur = Cursor(packet[5:])
    f = cur.number() - 1
    cur.done()
    posting = db.execute("SELECT js FROM posting WHERE f=?", (f,)).fetchone()
    work = Counter(posting_calls=1, posting_rows=int(posting is not None),
                   posting_bytes=len(posting[0]) if posting else 0)
    counts = Counter()
    if posting:
        events = unpack(posting[0])
        for pos in range(0, len(events), 400):
            group = events[pos:pos+400]
            stmt = "SELECT members FROM event WHERE j IN (" + ",".join("?" for _ in group) + ")"
            work["body_calls"] += 1
            for body, in db.execute(stmt, group):
                work.update(body_rows=1, body_bytes=len(body))
                counts.update(unpack(body))
    counts.pop(f, None)
    if len(counts) > K:
        threshold = nlargest(K, counts.values())[-1]
        selected = {i: v for i, v in counts.items() if v >= threshold}
    else:
        selected = counts
    work.update(positive=len(counts), selected=len(selected), excess=max(0, len(selected) - K))
    return frame(bytes([0]) + encode(selected)), work


@contextmanager
def endpoint(path):
    client_ledger, server_ledger = Seal(), Seal()
    resources = []
    errors = []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                self.request.settimeout(20)
                self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None)) as db:
                    db.execute("PRAGMA query_only=ON")
                    while (request := receive(self.request, eof=True)) is not None:
                        response, work = answer(db, request)
                        self.request.sendall(response)
                        server_ledger.register(request, response)
                        resources.append(dict(work))
            except BaseException as e:
                errors.append(repr(e))

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 20
        worker = Thread(target=server.handle_request)
        worker.start()
        try:
            with closing(socket.create_connection(server.server_address, timeout=20)) as client:
                client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

                def query(f, tie, prior):
                    request = frame(bytes([FRONTIER]) + vint(f + 1))
                    client.sendall(request)
                    response = receive(client)
                    values, mode = decode(response)
                    client_ledger.register(request, response)
                    return best(values, f, tie, prior), request, response, mode

                yield query, client_ledger, resources
        finally:
            worker.join(21)
            if worker.is_alive() or errors:
                raise RuntimeError((worker.is_alive(), errors))
            assert client_ledger.seal() == server_ledger.seal()
