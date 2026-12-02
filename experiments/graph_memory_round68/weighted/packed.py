"""Additional physical control after the initial page results: one random-access BLOB per nonempty issue."""
import argparse
from itertools import groupby
from pathlib import Path
import sqlite3
import tempfile
import zlib
from forecast import HERE, inputs
from policy import atoms
from rank import read,write

def pack(events):
    # The caller supplies SHA as bytes. The event-body pair count fits one byte in a 20-file pool.
    return b"".join(sha+bytes([len(body)//2])+body for sha,body in events)

def unpack(raw):
    i=0;events=[]
    while i<len(raw):
        sha=raw[i:i+20];size=2*raw[i+20];i+=21
        events.append((sha,raw[i:i+size]));i+=size
    assert i==len(raw)
    return events

def materialize(directory,page_size,compression,rows):
    file=directory/"packed.sqlite"
    db=sqlite3.connect(file)
    try:
        db.execute(f"PRAGMA page_size={page_size}")
        db.execute("PRAGMA journal_mode=off")
        db.execute("CREATE TABLE state(q INTEGER PRIMARY KEY,packed BLOB NOT NULL)")
        stored=0
        for qi,events in enumerate(rows):
            if events:
                raw=pack(events)
                if compression:
                    zipped=zlib.compress(raw)
                    raw=b"z"+zipped if len(zipped)<len(raw) else b"r"+raw
                db.execute("INSERT INTO state VALUES(?,?)",(qi,raw))
                stored+=len(raw)
        db.commit()
        for qi,events in enumerate(rows):
            row=db.execute("SELECT packed FROM state WHERE q=?",(qi,)).fetchone()
            payload=row[0] if row else b""
            if compression and payload:
                payload=zlib.decompress(payload[1:]) if payload[:1]==b"z" else payload[1:]
            assert unpack(payload)==events
        return dict(database_bytes=file.stat().st_size,packed_bytes=stored,issues=len(rows),nonempty=sum(map(bool,rows)))
    finally:
        db.close()
        file.unlink(missing_ok=True)

def main(verify):
    panels=inputs();out={}
    with tempfile.TemporaryDirectory(prefix="r68-packing-",dir=HERE.parents[3]) as tmp:
        for tag,panel in panels.items():
            ranks=read(HERE/(tag+"-ranks.json.gz"));o={};out[tag]=o
            for name in ("full","certified5","certified10"):
                rows=[]
                for q,row in sorted(panel.items()):
                    ids,weights,empty=atoms(row)
                    keep=range(len(ids)) if name=="full" else ranks[q]["cutoffs"][name.removeprefix("certified")]["all_controls"]["kept"]
                    rows.append([(bytes.fromhex(ids[i]),bytes(v for pair in weights[i] for v in pair)) for i in keep])
                o[name]={}
                for page_size in (512,4096):
                    for codec in ("raw","adaptive_zlib"):
                        key=f"{page_size}/{codec}"
                        o[name][key]=materialize(Path(tmp),page_size,codec!="raw",rows)
    if verify:
        assert out==read(HERE/"packed.json")
    else:
        write(HERE/"packed.json",out)
    print({t:{m:v["4096/raw"]["database_bytes"] for m,v in r.items()} for t,r in out.items()})

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
