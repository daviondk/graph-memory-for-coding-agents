"""Exhaustive mask and complete membership checks using an independent literal ranker and codec reader."""
import argparse
from collections import Counter
from contextlib import ExitStack
from fractions import Fraction
from hashlib import sha256
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark import HERE,codec,load_panel


def varint(x):
    out=[]
    while True:
        x,low=divmod(x,128)
        out.append(low+(128 if x else 0))
        if not x:
            return bytes(out)


def decode(buf,offset):
    total=0
    for shift in range(0,8*len(buf),7):
        byte=buf[offset]
        offset+=1
        total+=(byte%128)<<shift
        if byte<128:
            return total,offset
    raise ValueError("Incomplete integer")


def literal(window,mask):
    total,priority={},{}
    for j,(n,files) in enumerate(window):
        if mask&(1<<j):
            for idx,file in enumerate(files):
                total[file]=total.get(file,0)+Fraction(1,n)
                priority[file]=(-j,idx)
    return tuple(sorted(total,key=lambda f:(-total[f],*priority[f]))[:3])


def audit(label,folder):
    streams=load_panel(label)
    if not streams:
        return {"no_queries":True}
    expected=codec.read(HERE/"results.json")[label]
    with ExitStack() as stack:
        dbs={}
        counted=Counter()
        digests={}
        earliest=None
        for mode in codec.MODES:
            states,rows=codec.prepare(streams,"exceptions" if mode=="tagged" else mode)
            if mode=="tagged":
                rows=[(s,t,codec.pack(b)) for s,t,b in rows]
            dst=folder/f"{label}-{mode}.sqlite"
            codec.build(dst,"raw",states,rows)
            dbs[mode]=db=sqlite3.connect(dst)
            stack.callback(db.close)
            src_hash=sha256()
            marked=0
            for sid,t,b in db.execute("SELECT s,t,b FROM body ORDER BY s,t"):
                den,files=streams[sid][t]
                offset=0
                if mode=="tagged" and b[:2]==bytes((128,0)):
                    size,end=decode(b,2)
                    offset=end+size
                    marked+=1
                    records=[]
                    while end<offset:
                        file,end=decode(b,end)
                        age,end=decode(b,end)
                        records.append([file,age])
                    assert end==offset and all(f not in files[:3] for f,_ in records)
                    counted["extra_pairs"]+=len(records)
                    if earliest is None:
                        earliest=dict(session=sid,event=t,pairs=records)
                elif mode in ("exceptions","answers_raw"):
                    size,end=decode(b,0)
                    offset=end+size
                raw=b[offset:]
                assert raw==b"".join(varint(v) for v in (den,*files))
                assert raw[:2]!=bytes((128,0))
                src_hash.update(b"".join(varint(v) for v in (sid,t,len(raw)))+raw)
                counted["roundtripped_rows"]+=1
            if mode=="tagged":
                assert marked==expected[mode]["marked_events"]
                counted["tagged_rows"]=marked
            digests[mode]=src_hash.hexdigest()
        assert len(set(digests.values()))==1
        for sid,seq in enumerate(streams):
            alphabet={f for _,fs in seq for f in fs}|{0}
            for right in range(len(seq)):
                for left in range(max(0,right-15),right+1):
                    win=seq[left:right+1]
                    truth={file for mask in range(1<<len(win)) for file in literal(win,mask)}
                    heads={f for _,fs in win for f in fs[:3]}
                    assert heads<=truth
                    counted["head_only_wrong"]+=heads!=truth
                    counted["head_only_omissions"]+=len(truth-heads)
                    counted["windows"]+=1
                    counted["masks"]+=1<<len(win)
                    counted["point_pairs"]+=len(alphabet)
                    for mode,db in dbs.items():
                        assert codec.lookup(db,mode,(sid,left,right,None))==tuple(sorted(truth))
                        for file in alphabet:
                            assert codec.lookup(db,mode,(sid,left,right,file))==(file in truth)
        assert counted["windows"]==expected["raw"]["all"]["n"]
        return dict(counts=dict(counted),canonical_sha256=digests["raw"],first_tag=earliest)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    with TemporaryDirectory(dir=HERE,prefix=".audit-") as tmp:
        output={label:audit(label,Path(tmp)) for label in ("swe-agent","nvidia")}
    codec.save(HERE/"audit.json",output,args.verify)
    print(output)
