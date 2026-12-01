"""Replay a recorded client snapshot against its read-only SQLite event history over loopback TCP."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
import json
from pathlib import Path
import socket
import sqlite3
from threading import Thread

HERE = Path(__file__).resolve().parent


def vint(value):
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def numbers(data):
    value = shift = 0
    for byte in data:
        value |= (byte & 127) << shift
        if byte < 128:
            yield value
            value = shift = 0
        else:
            shift += 7
    if shift:
        raise ValueError("Incomplete varint")


def gaps(ids):
    return b"".join(vint(a-b-1) for a,b in zip(ids,[-1]+ids))


def encode_scores(scores):
    ordered = sorted(scores)
    flat = vint(2*len(ordered)) + b"".join(vint(a-b-1)+vint(scores[a]) for a,b in zip(ordered,[-1]+ordered))
    groups = defaultdict(list)
    for i in ordered:
        groups[scores[i]].append(i)
    by_score = sorted(groups)
    packed = bytearray(vint(2*len(groups)+1))
    for score, prev in zip(by_score,[0]+by_score):
        ids = groups[score]
        span = 1+(ids[-1]-ids[0])//8
        mask = sum(1 << (i-ids[0]) for i in ids).to_bytes(span, "little")
        sparse = vint(2*len(ids))+gaps(ids)
        dense = vint(2*len(ids)+1)+vint(ids[0])+vint(span)+mask
        packed.extend(vint(score-prev-1) + min((sparse, dense), key=len))
    return min((flat, bytes(packed)), key=len)


class Cursor:
    def __init__(self, data):
        self.data = data
        self.i = 0

    def number(self):
        value = shift = 0
        while self.i < len(self.data):
            byte = self.data[self.i]
            self.i += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7
        raise ValueError("Missing or incomplete varint")

    def take(self, n):
        out = self.data[self.i:self.i+n]
        self.i += n
        if len(out) != n:
            raise ValueError("Truncated frame")
        return out


def decode_scores(data):
    cur = Cursor(data)
    header = cur.number()
    out = {}
    if header % 2:
        score = 0
        for _ in range(header//2):
            score += cur.number()+1
            shape = cur.number()
            if shape % 2:
                start = cur.number()
                bits = cur.take(cur.number())
                ids = [start+8*p+b for p,byte in enumerate(bits) for b in range(8) if byte & (1<<b)]
            else:
                ids = []
                index = -1
                for _ in range(shape//2):
                    index += cur.number()+1
                    ids.append(index)
            if len(ids) != shape//2:
                raise ValueError("Invalid group")
            out.update((i,score) for i in ids)
    else:
        index = -1
        for _ in range(header//2):
            index += cur.number()+1
            out[index] = cur.number()
    if cur.i != len(data):
        raise ValueError("Trailing bytes")
    return out


def frame(op, data):
    return (len(data)+1).to_bytes(4,"big") + bytes([op]) + data


def fetch(db, case_id, req):
    opcode = req[4]
    cur = Cursor(req[5:])
    anchor = cur.number()-1
    sql = Counter()
    if opcode == 5:
        targets = []
        prev = -1
        for _ in range(cur.number()):
            prev += cur.number()+1
            targets.append(prev)
        if not targets or anchor in targets:
            raise ValueError("Expected distinct candidates")
        keys = [anchor, *targets]
        postings = {}
        for start in range(0,len(keys),400):
            page = keys[start:start+400]
            stmt = "SELECT f,ids FROM posting WHERE snap=? AND f IN ("+",".join("?" for _ in page)+")"
            sql["posting_calls"] += 1
            for i, raw in db.execute(stmt,(case_id,*page)):
                postings[i] = set(numbers(raw))
                sql.update(posting_rows=1, posting_bytes=len(raw))
        events = postings.get(anchor,set())
        payload = b"".join(vint(len(events.intersection(postings.get(i,())))) for i in targets)
    elif opcode == 4:
        row = db.execute("SELECT ids FROM posting WHERE snap=? AND f=?", (case_id,anchor)).fetchone()
        sql.update(posting_calls=1, posting_rows=int(row is not None), posting_bytes=len(row[0]) if row else 0)
        ids = list(numbers(row[0])) if row else []
        counts = Counter()
        for start in range(0,len(ids),400):
            page = ids[start:start+400]
            stmt = "SELECT members FROM event WHERE snap=? AND j IN ("+",".join("?" for _ in page)+")"
            sql["body_calls"] += 1
            for raw, in db.execute(stmt,(case_id,*page)):
                counts.update(numbers(raw))
                sql.update(body_rows=1, body_bytes=len(raw))
        counts.pop(anchor,None)
        scores = sorted(counts.values(),reverse=True)
        cutoff = scores[11] if len(scores)>=12 else 1
        payload = encode_scores({i:n for i,n in counts.items() if n>=cutoff})
    else:
        raise ValueError("Unknown request")
    if cur.i != len(cur.data):
        raise ValueError("Trailing request bytes")
    return frame(0,payload), dict(sql)


def block(sock, length):
    data = bytearray()
    while len(data)<length:
        chunk = sock.recv(length-len(data))
        if not chunk:
            if not data:
                return None
            raise ValueError("Incomplete TCP frame")
        data.extend(chunk)
    return bytes(data)


def receive(sock):
    header = block(sock,4)
    if header is None:
        return None
    size = int.from_bytes(header,"big")
    if not 0 < size < (1<<20):
        raise ValueError("Unexpected frame size")
    return header + block(sock,size)


@contextmanager
def endpoint(case_id, path):
    with closing(socket.create_server(("127.0.0.1",0))) as listener:
        listener.settimeout(8)
        work = []
        errors = []
        def serve():
            try:
                conn, _ = listener.accept()
                with closing(conn), closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
                    conn.settimeout(8)
                    db.execute("PRAGMA query_only=ON")
                    while (request := receive(conn)) is not None:
                        reply, cost = fetch(db,case_id,request)
                        work.append(cost)
                        conn.sendall(reply)
            except Exception as exc:
                errors.append(repr(exc))
        worker = Thread(target=serve)
        worker.start()
        try:
            with closing(socket.create_connection(listener.getsockname(),timeout=8)) as client:
                def exchange(request):
                    client.sendall(request)
                    response = receive(client)
                    if response is None or response[4] != 0:
                        raise ValueError("Missing successful response")
                    return response, work[-1]
                yield exchange
        finally:
            worker.join(10)
            if errors or worker.is_alive():
                raise RuntimeError(("SQLite/loopback server", errors))


def mapping(obj):
    return {int(i):n for i,n in obj.items()}


def rank(case, scores, prior):
    ids = (i for i in range(len(prior)) if i != case["anchor"])
    ordered = sorted(ids, key=lambda i:(-scores.get(i,0),-prior[i],i))
    return [[i,scores.get(i,0)] for i in ordered[:8]]


def run(case, priority, exchange, verify):
    tie = case["priority"].copy()
    i = case["focus"]
    if priority is not None:
        tie[i] = priority
    known = mapping(case["known"])
    delta = mapping(case["changed"])
    last, floor = rank(case,known,tie)[-1]
    threshold = (floor,tie[last],-last)
    targets = sorted(i for i,d in delta.items() if (case["bound"]+d,tie[i],-i) > threshold)
    req = res = b""
    cost = {}
    if targets:
        req = frame(5,vint(case["anchor"]+1)+vint(len(targets))+gaps(targets))
        res,cost = exchange(req)
        actual = dict(zip(targets,numbers(res[5:]),strict=True))
        known.update(actual)
    result = dict(case=case["case"],repo=case["repo"],anchor=case["names"][case["anchor"]],
                  prefix=case["prefix"], focus=case["names"][i],priority=tie[i],
                  mode="recorded" if tie==case["priority"] else "counterfactual",
                  targets=targets,rank=rank(case,known,tie),wire=len(req)+len(res),
                  request=req.hex(),reply=res.hex(),sql=cost)
    if result["mode"]=="recorded":
        assert (req.hex(),res.hex()) == (case["observed"]["request"],case["observed"]["reply"])
    if verify:
        trial = frame(4,vint(case["anchor"]+1))
        full, metrics = exchange(trial)
        values = decode_scores(full[5:])
        assert rank(case,values,tie) == result["rank"]
        assert (trial.hex(),full.hex()) == (case["full"]["request"],case["full"]["reply"])
        result["full_comparison"] = dict(exact=True,wire=len(trial)+len(full),sql=metrics)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case",type=int,choices=(1,2,3),default=1)
    parser.add_argument("--priority",type=int,choices=range(33),metavar="0..32")
    parser.add_argument("--verify",action="store_true",help="Send an additional complete frontier query for comparison.")
    args = parser.parse_args()
    case = json.loads((HERE/"cases.json").read_bytes())[args.case-1]
    with endpoint(args.case,HERE/"examples.sqlite") as exchange:
        result = run(case,args.priority,exchange,args.verify)
    result["rank"] = [(case["names"][i],s) for i,s in result["rank"]]
    result["targets"] = [case["names"][i] for i in result["targets"]]
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
