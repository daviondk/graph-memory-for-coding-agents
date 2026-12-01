"""Run a local, standard-library SQLite demonstration. Each request gets an isolated database."""
import argparse
from collections import Counter
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs,urlsplit

HERE=Path(__file__).resolve().parent
DATABASE=HERE/"examples.sqlite"


def read_var(data,pos):
    number=shift=0
    while True:
        byte=data[pos]
        pos+=1
        number|=(byte&127)<<shift
        if byte<128:
            return number,pos
        shift+=7


def var(value):
    out=bytearray()
    while value>127:
        out.append(128+(value&127))
        value>>=7
    out.append(value)
    return bytes(out)


def encode_ids(ids):
    last=-1
    out=bytearray()
    for f in sorted(ids):
        out.extend(var(f-last-1))
        last=f
    return bytes(out)


def ids(data):
    pos=0
    last=-1
    result=[]
    while pos<len(data):
        gap,pos=read_var(data,pos)
        last+=gap+1
        result.append(last)
    return result


def pack(values):
    out=bytearray()
    last=-1
    for f,mask in sorted(values.items()):
        if mask:
            out.extend(var(f-last-1))
            out.append(mask)
            last=f
    return bytes(out)


def unpack(blob):
    result={}
    pos=0
    last=-1
    while pos<len(blob):
        gap,pos=read_var(blob,pos)
        last+=gap+1
        result[last]=blob[pos]
        pos+=1
    return result


def open_source():
    return sqlite3.connect(DATABASE.resolve().as_uri()+"?mode=ro",uri=True)


def cases():
    with closing(open_source()) as db:
        return [dict(id=key,project=repo,step=step,anchor=anchor)
                for key,repo,step,anchor in db.execute(
                    "SELECT c.id,c.repo,c.prefix,p.path FROM cases c JOIN catalog p "
                    "ON p.c=c.id AND p.f=c.anchor ORDER BY c.id")]


def rank(values,paths,anchor,prior,method):
    ordered={f:(m.bit_count() if method=="count" else m) for f,m in values.items()}
    ranked=sorted((f for f in paths if f!=anchor),key=lambda f:(-ordered.get(f,0),-prior[f],f))[:8]
    return [dict(id=f,path=paths[f],score=ordered.get(f,0),mask=values.get(f,0)) for f in ranked]


def execute(db,key,advance):
    if not 0<=advance<=8:
        raise ValueError("Advance must be an integer from zero through eight.")
    case=db.execute("SELECT repo,prefix,sha,anchor FROM cases WHERE id=?",(key,)).fetchone()
    if not case:
        raise ValueError("Unknown example.")
    repo,t,sha,anchor=case
    paths=dict(db.execute("SELECT f,path FROM catalog WHERE c=?",(key,)))
    old,=db.execute("SELECT body FROM masks WHERE c=?",(key,)).fetchone()
    initial=unpack(old)
    for offset in range(advance):
        step=t+offset
        db.execute("INSERT INTO event VALUES(?,?,?,?)",(key,step,"modeled",encode_ids([anchor])))
        db.execute("INSERT OR REPLACE INTO recent VALUES(?,?,?)",(key,step%32,encode_ids([anchor])))
        body,=db.execute("SELECT body FROM masks WHERE c=?",(key,)).fetchone()
        aged={f:m>>1 for f,m in unpack(body).items() if m>>1}
        db.execute("UPDATE masks SET body=? WHERE c=?",(pack(aged),key))
        old_slots,encoded=db.execute("SELECT occupancy,refs FROM posting WHERE c=?",(key,)).fetchone()
        refs=ids(encoded)
        if old_slots&128:
            refs.pop(0)
        db.execute("UPDATE posting SET occupancy=?,refs=? WHERE c=?",
                   ((old_slots<<1)&255,encode_ids(refs),key))
    refs_input=[]
    def coordinates(blob,mark):
        refs_input.append(len(blob))
        ages=[age for age in reversed(range(8)) if mark&(1<<age)]
        return json.dumps([j*256+(128>>age) for j,age in zip(ids(blob),ages,strict=True)])
    db.create_function("coords",2,coordinates)
    join=""" FROM posting p CROSS JOIN json_each(coords(p.refs,p.occupancy)) AS v
              CROSS JOIN event e ON e.c=p.c AND e.step=(v.value >> 8)
              WHERE p.c=? AND length(p.refs)>0"""
    raw=db.execute("SELECT e.body,(v.value & 255)"+join,(key,)).fetchall()
    def add(out,body,weight):
        for f in ids(body):
            if f!=anchor:
                out[f]=out.get(f,0)|weight
    source={}
    for body,weight in raw:
        add(source,body,weight)
    source_ref_bytes=sum(refs_input)
    refs_input.clear()

    class Combine:
        def __init__(self):
            self.out={}
        def step(self,body,weight):
            add(self.out,body,weight)
        def finalize(self):
            return pack(self.out)
    db.create_aggregate("combine",2,Combine)
    from_join,=db.execute("SELECT coalesce(combine(e.body,v.value & 255),X'')"+join,(key,)).fetchone()
    source_row=db.execute("SELECT body FROM masks WHERE c=? AND length(body)>0",(key,)).fetchone()
    direct,=db.execute("SELECT coalesce((SELECT body FROM masks WHERE c=?),X'')",(key,)).fetchone()
    assert direct == (source_row[0] if source_row else b"")
    assert from_join==direct and unpack(direct)==source
    prior=Counter()
    for body, in db.execute("SELECT body FROM recent WHERE c=?",(key,)):
        prior.update(ids(body))
    window=[]
    for age,(step,event_sha,body) in enumerate(db.execute(
            "SELECT step,sha,body FROM event WHERE c=? ORDER BY step DESC LIMIT 8",(key,))):
        names=[paths[f] for f in ids(body)]
        window.append(dict(age=age,step=step,sha=event_sha,paths=names))
    groups={}
    for method in ("count","half"):
        counted=rank(source,paths,anchor,prior,method)
        from_mask=rank(unpack(direct),paths,anchor,prior,method)
        assert from_mask==counted
        naive=rank(initial,paths,anchor,prior,method)
        groups[method]=dict(ranks=counted,naive=naive,matched=counted==from_mask,
                            divergent=sum((r["id"],r["score"])!=(n["id"],n["score"])
                                          for r,n in zip(counted,naive,strict=True)))
    return dict(case=key,repo=repo,prefix=t,query_sha=sha,anchor=paths[anchor],advance=advance,
                incident=window,ranks=groups,source=dict(join_blob=sum(len(r[0]) for r in raw),
                join_integers=len(raw),join_rows=len(raw),ref_input=source_ref_bytes,
                mask_blob=len(direct),mask_rows=int(source_row is not None)),
                positive=dict(join_blob=len(from_join),mask_blob=len(direct),bytes_hex=direct.hex()))


def evaluate(key,advance):
    with closing(open_source()) as disk, closing(sqlite3.connect(":memory:")) as db:
        disk.backup(db)
        return execute(db,key,advance)


class Server(BaseHTTPRequestHandler):
    def send(self,data,content_type,code=200):
        self.send_response(code)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parts=urlsplit(self.path)
        if parts.path=="/":
            self.send((HERE/"index.html").read_bytes(),"text/html; charset=utf-8")
            return
        try:
            if parts.path=="/api/cases":
                result=cases()
            elif parts.path=="/api/state":
                args=parse_qs(parts.query,strict_parsing=True)
                result=evaluate(args["case"][0],int(args["advance"][0]))
            else:
                self.send(b"Unknown resource","text/plain",404)
                return
            self.send(json.dumps(result).encode(),"application/json")
        except (ValueError,KeyError) as err:
            self.send(json.dumps({"error":str(err)}).encode(),"application/json",400)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    serve=sub.add_parser("serve")
    serve.add_argument("--port",type=int,default=8753)
    sub.add_parser("list")
    explain=sub.add_parser("explain")
    explain.add_argument("--case",required=True)
    explain.add_argument("--advance",type=int,default=0)
    args=parser.parse_args()
    if args.action=="serve":
        with ThreadingHTTPServer(("127.0.0.1",args.port),Server) as server:
            print(f"http://127.0.0.1:{server.server_port}/",flush=True)
            server.serve_forever()
    else:
        print(json.dumps(cases() if args.action=="list" else evaluate(args.case,args.advance),indent=2))


if __name__=="__main__":
    main()
