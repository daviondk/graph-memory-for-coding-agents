"""Audit the sealed operations with separate SQLite engines and charge the data movement."""
import argparse
from collections import Counter
import json
import sqlite3

import numpy as np

from forecast import (ARMS,BUDGETS,HERE,MASK,MULT,OFFSET,OPS,PANELS,digest,get,kind,mapped,
                      omit,provenance,put,require,sources)
import sqlcodec


def rawbytes(xs):
    text="".join(format(x,"013x") for x in xs)
    return bytes.fromhex(text + ("0" if len(text)%2 else ""))


def uleb(x):
    return max(1,(x.bit_length()+6)//7)


def sum_leb(xs):
    return sum(map(uleb,xs))


def state_words(k,xs,j):
    if k=="raw": return xs
    if k=="xor": return [x^xs[0] for x in xs[1:]]
    if k=="literal": return [x for i,x in enumerate(xs) if i!=j]
    return []


def response_options(op,status,p,q,j):
    d=len(p)
    if status!=1: return 0,0
    if op=="missing": return 52,uleb(p[j])
    if op=="fused": return 52*d,sum_leb(p)
    if op=="ordinal": return (d-1).bit_length(),uleb(p.index(q))
    return 0,0


def add_write(c,k,d,j,p,pnative):
    c["sources"]+=1
    c["kind_"+k]+=1
    c["shared_bytes"]+=len(rawbytes(p))
    c["native_shared_bytes"]+=sum_leb(pnative)
    words=state_words(k,p,j)
    c["client_bytes"]+=len(rawbytes(words))
    c["client_bits"]+=52*len(words)
    c["native_client_bytes"]+=sum_leb(state_words(k,pnative,j))
    if k in ("xor","fused"):
        c["postings"]+=d
        c["posting_key_bytes"]+=15*d
    if k=="xor":
        c["ordinal_write_bytes"]+=d*(((d-1).bit_length()+7)//8)
        c["ordinal_write_bits"]+=d*(d-1).bit_length()
        c["native_ordinal_write_bytes"]+=sum(uleb(i) for i in range(d))


def pair(taskmap,left,right,metric):
    diffs=[]
    for _,arms in sorted(taskmap.items()):
        n=arms[left]["requests"]
        if n:
            diffs.append((arms[left].get(metric,0)-arms[right].get(metric,0))/n)
    arr=np.asarray(diffs,dtype=float)
    if not len(arr):
        return dict(n=0)
    boot=np.random.default_rng(830506).choice(arr,(10000,len(arr))).mean(axis=1)
    return dict(n=len(arr),mean=float(np.mean(arr)),ci=np.quantile(boot,[.025,.975]).tolist(),
                lower=int((arr<0).sum()),higher=int((arr>0).sum()),tied=int((arr==0).sum()))


def evaluate(verify):
    seal=get("seal.json")
    require(seal["sources"]==sources() and all(digest(HERE/f)==h for f,h in seal["files"].items()),"sealed data")
    forecasts=get("forecasts.json.gz")
    trained=get("training.json")
    inv=pow(MULT,-1,1<<52)
    reached=set()
    taskbank={}
    results={}
    for panel in PANELS:
        taskbank[panel]={b:{} for b in BUDGETS}
        widths=Counter()
        coverage=Counter()
        for sid,task,project,records in provenance.panel_sessions(panel):
            key=panel+"/"+sid
            ftask,fproject,frows=forecasts[key]
            require(key not in reached and ftask==task and fproject==project and len(records)==len(frows),
                    "matching frozen source schedule")
            reached.add(key)
            coverage["sessions"]+=1
            if not any(rec.queries for rec in records):
                coverage["zero_request_sessions"]+=1
            for record in records:
                width=len(record.paths)
                widths[width,"sources"]+=1
                widths[width,"requests"]+=len(record.queries)
                widths[width,"hits"]+=sum(q in record.paths for _,q in record.queries)
            for bi,budget in enumerate(BUDGETS):
                require(task not in taskbank[panel][budget],"unique task in panel")
                counters={}
                taskbank[panel][budget][task]=counters
                for ai,arm in enumerate(ARMS):
                    db=sqlcodec.Session()
                    c=Counter(requests=0)
                    counters[arm]=c
                    try:
                        for index,(record,frow) in enumerate(zip(records,frows,strict=True)):
                            pn=tuple(record.paths)
                            p=tuple(mapped(panel,x) for x in pn)
                            d=len(p)
                            require(d==frow[0],"frozen width")
                            k=kind(budget,arm,d)
                            j=omit(arm,d,trained)
                            add_write(c,k,d,j,p,pn)
                            db.write(index,p,k,j)
                            if budget=="fixed4" and arm not in ("Fused","FullRaw"):
                                c["reserved_client_bytes"]+=26
                            else:
                                c["reserved_client_bytes"]+=len(rawbytes(state_words(k,p,j)))
                            for (seq,qn),(fseq,ops) in zip(record.queries,frow[1],strict=True):
                                q=mapped(panel,qn)
                                output,op,status,rb=db.read(index,q,k,j)
                                expected=pn if qn in pn else ()
                                decoded=tuple(((x-OFFSET)*inv)&MASK for x in output) if panel.startswith("CursorRead") else tuple(output)
                                require(decoded==expected and rawbytes(output)==(rawbytes(p) if expected else b""),
                                        "literal independent ordered answer")
                                fop,fstatus,fbytes=ops[bi*len(ARMS)+ai]
                                require(seq==fseq and op==OPS[fop] and status==fstatus and rb==fbytes,
                                        "forecast vs SQLite operation/status/observed BLOB length")
                                logical,native=response_options(op,status,pn,qn,j)
                                stmt=int(status>=0)
                                sendq=op in ("ordinal","membership","singleton","fused")
                                sendpos=op in ("membership","missing")
                                reqbytes=8*stmt+7*sendq+2*sendpos
                                c.update(requests=1,hits=int(bool(expected)),sql=stmt,returned_rows=int(status==1),
                                         absent_rows=int(status==0),returned_bytes=rb,response_bits=logical,
                                         response_bits_with_status=logical+stmt,response_bytes_with_status=rb+stmt,
                                         caller_bytes=len(rawbytes(output)),request_model_bytes=reqbytes,
                                         roundtrip_model_bytes=reqbytes+rb+stmt,native_returned_bytes=native)
                                c["op_"+op]+=1
                                if d==5:
                                    c["width5_returned_bytes"]+=rb
                                    c["width5_hits"]+=bool(expected)
                                    c["width5_requests"]+=1
                        stats=db.stats()
                        require(c["client_bytes"]==stats["client_bytes"] and c["shared_bytes"]==stats["archive_bytes"]
                                and c["postings"]==stats["postings"] and c["ordinal_write_bytes"]==stats["ordinal_bytes"],
                                "independent write accounting")
                        require((c["sql"],c["returned_rows"],c["absent_rows"],c["returned_bytes"]) ==
                                (stats["read_statements"],stats["positive_rows"],stats["absent_rows"],stats["payload_bytes"]),
                                "independent SQLite read accounting")
                        c["page_bytes"]=stats["page_bytes"]
                        c["empty_page_bytes"]=stats["empty_page_bytes"]
                    finally:
                        db.close()
        results[panel]=dict(coverage=dict(coverage),widths={str(d):{n:widths[d,n] for n in ("sources","requests","hits")}
                                                  for d in sorted({d for d,_ in widths})})
        for budget,bytask in taskbank[panel].items():
            totals={arm:dict(sum((Counter(arms[arm]) for arms in bytask.values()),Counter())) for arm in ARMS}
            pairs={r:{metric:pair(bytask,"Xor",r,metric) for metric in ("returned_bytes","response_bits_with_status",
                          "roundtrip_model_bytes","native_returned_bytes","sql","page_bytes")}
                   for r in ARMS if r!="Xor"}
            results[panel][budget]=dict(totals=totals,xor_minus=pairs)
            if budget=="fixed4":
                print(panel, "Xor - TrainedLiteral bytes/request",pairs["TrainedLiteral"]["returned_bytes"])
    require(reached==set(forecasts),"all frozen sessions")
    put("results.json",dict(sqlite_version=sqlite3.sqlite_version,
                            training_omission_table_bytes=len(json.dumps(trained["omitted"],separators=(",",":"),sort_keys=True).encode()),
                            panels=results),verify)
    put("task-counts.json.gz",taskbank,verify)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    evaluate(cli.parse_args().verify)

