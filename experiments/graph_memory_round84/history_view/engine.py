"""Execute a small, offline SQLite exhibit on the included anonymous fixture."""
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"general"))
sys.path.insert(0,str(HERE.parent/"history"))
import plans
import wide

PLANS=("Fused","UniformParts","Adaptive","PlusByte")
CASES=("old","multiple","empty")
SCOPES=("latest","history")
CATALOG=json.loads((HERE/"fixture.json").read_text(encoding="utf-8"))
SQL="""SELECT p.s,coalesce(v.reply,a.data) FROM posting p
       LEFT JOIN variants v ON v.s=p.s AND v.ref=p.ref
       LEFT JOIN archive a ON a.s=p.s AND p.ref IS NULL
       WHERE p.file=? ORDER BY p.s"""


class Client(plans.Client):
    def write(self,words):
        if self.mode!="PlusByte" or len(words)<=4:
            return super().write(words,True)
        code,state=wide.sketch(words,1)
        self.filtered.append(len(self.codes))
        self.widths.append(len(words))
        self.codes.append(code)
        return [wide.reply(state,j) for j in range(len(words))]

    def needs_sql(self,q):
        if self.mode!="PlusByte":
            return self.route(q)[0]
        for i in self.filtered:
            d=self.widths[i]
            if wide.start(d,1)==0:
                return True
            t,tags,_=wide.inspect(self.codes[i],d,1)
            if q & ((1<<t)-1) in tags:
                return True
        return False

    def restore(self,i,q,blob):
        if self.mode=="PlusByte":
            return wide.recover(self.codes[i],self.widths[i],q,blob,1)
        return self.decode(i,q,blob)


def aliases():
    result={}
    for words,calls in CATALOG["records"]:
        for x in [*words,*(q for _,q in calls)]:
            result.setdefault(x,f"F{len(result)+1}")
    return result


def run(name,records,q):
    db=sqlite3.connect(":memory:")
    try:
        db.executescript("""CREATE TABLE archive(s BLOB PRIMARY KEY,data BLOB NOT NULL) WITHOUT ROWID;
           CREATE TABLE posting(file INTEGER,s BLOB,ref INTEGER,PRIMARY KEY(file,s)) WITHOUT ROWID;
           CREATE TABLE variants(s BLOB,ref INTEGER,reply BLOB,PRIMARY KEY(s,ref)) WITHOUT ROWID;""")
        client=Client(name)
        offsets={}
        for i,(ident,words) in enumerate(records):
            offsets[ident]=i
            key=ident.to_bytes(8,"big")
            replies=client.write(words)
            db.execute("INSERT INTO archive VALUES(?,?)",(key,plans.raw(words)))
            if name!="Fused" and len(words)<=4:
                continue
            if replies:
                refs={b:j for j,b in enumerate(dict.fromkeys(replies))}
                db.executemany("INSERT INTO variants VALUES(?,?,?)",[(key,num,b) for b,num in refs.items()])
                links=[refs[b] for b in replies]
            else:
                links=[None]*len(words)
            db.executemany("INSERT INTO posting VALUES(?,?,?)",[(x,key,ref) for x,ref in zip(words,links,strict=True)])
        found={records[i][0]:(row,"local") for i,row in client.local(q,Counter()).items()}
        observed=[]
        db.set_trace_callback(lambda s: observed.append(s) if s.lstrip().upper().startswith("SELECT") else None)
        external=db.execute(SQL,(q,)).fetchall() if client.needs_sql(q) else []
        db.set_trace_callback(None)
        for key,b in external:
            ident=int.from_bytes(key,"big")
            if ident in found:
                raise ValueError("duplicate matching source")
            found[ident]=(client.restore(offsets[ident],q,b),"archive")
        blob=sum(len(b) for _,b in external)
        keys=sum(len(k) for k,_ in external)
        return dict(name=name,selects=len(observed),rows=len(external),blob_bytes=blob,key_bytes=keys,
                    modeled_bytes=16*len(observed)+blob+keys),found
    finally:
        db.close()


def world(case="old",scope="history",plan="PlusByte"):
    if case not in CASES or scope not in SCOPES or plan not in PLANS:
        raise ValueError("Choose a listed opening, history scope and query plan.")
    last,step,q=CATALOG["cases"][case]
    if [step,q] not in CATALOG["records"][last][1]:
        raise ValueError("unobserved file opening in fixture")
    prefix=[(i,tuple(r[0])) for i,r in enumerate(CATALOG["records"][:last+1])]
    records=prefix[-1:] if scope=="latest" else prefix
    oracle={i:r for i,r in records if q in r}
    nick=aliases()
    metrics=[]
    result=None
    for name in PLANS:
        counts,found=run(name,records,q)
        if {i:r for i,(r,_) in found.items()}!=oracle or counts["selects"]>1:
            raise ValueError("literal all-source oracle mismatch")
        metrics.append(counts)
        if name==plan:
            result=[dict(source=i,width=len(words),files=[nick[x] for x in words],ids=[f"{x:013x}" for x in words],
                         delivery=delivery) for i,(words,delivery) in sorted(found.items())]
    return dict(session=CATALOG["session"],run=CATALOG["run"],case=case,scope=scope,plan=plan,
                step=step,file=nick[q],file_id=f"{q:013x}",latest=last,source_count=len(records),
                answer=result,plans=metrics,available=list(CASES))
