"""Replay a selected observed open with the original placement, SQL and reply codecs."""
from collections import Counter
from functools import lru_cache
import gzip
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"runtime.zip"))
from alternatives import FIRST, RELATIVE, decode as decode_codec, images
from layout import InternPool
from placement import classify, image, lookup, make, widths
from routes import previous
from wire import Archive, Predicate, choose, parse, parse_rows


METHODS=("HybridLRU","InternPool","PlusBoth")
CODECS=("Rows","Control","Shared","Standard","Combined")
MENUS={"Control":list(range(4)),"Shared":list(range(5)),
       "Standard":list(range(4))+list(range(FIRST,RELATIVE+1)),"Combined":list(range(RELATIVE+1))}
PREDICATES=("Global","Pushdown")
LABELS=("No source filter","Include list","Exclude list","Include bitmap","Exclude bitmap","Source range")


def check(ok,label):
    if not ok:
        raise ValueError(label)


@lru_cache(maxsize=1)
def inputs():
    return json.loads(gzip.decompress((HERE/"sessions.json.gz").read_bytes()))


@lru_cache(maxsize=1)
def menu():
    return [{"id":k,"index":i,"opens":sum(len(c) for _,c in rows),"sources":len(rows)}
            for i,(k,rows) in enumerate(sorted(inputs().items()),1)]


class TracedArchive(Archive):
    def __init__(self):
        self.statements=[]
        super().__init__()

    def _trace(self,sql):
        super()._trace(sql)
        if self.active_query and sql.lstrip().upper().startswith("SELECT"):
            self.statements.append(" ".join(sql.split()))


def resident(plan):
    data=image(plan)
    return len(data) if isinstance(data,bytes) else sum(len(b) for b in data)


def inspect(plan,file,server,predicate,codec):
    local,maybe=classify(plan,file)
    chosen=choose(file,maybe,local) if maybe and predicate=="Pushdown" else Predicate(0)
    initial=resident(plan)
    answer=dict(local)
    original_rows=[]
    sent_rows=[]
    anchors={}
    packet=response=b""
    menu_sizes={}
    codec_mode=None
    server.statements.clear()
    if maybe:
        packet=chosen.packet(file)
        q,on_server=parse(packet)
        check(q==file and on_server==chosen,"request decoding")
        if codec=="Rows":
            response=server.exchange(packet)
            original_rows=parse_rows(response)
            sent_rows=[(k,previous.unraw(raw,widths(plan)[k])) for k,raw in original_rows]
        else:
            original_rows=[(int.from_bytes(k,"big"),v) for k,v in server.query(q)]
            expected=[]
            for k,raw in original_rows:
                row=previous.unraw(raw,widths(plan)[k])
                if on_server.admits(k):
                    expected.append((k,row))
                else:
                    anchors[k]=row
            own={k:v for k,v in local.items() if not chosen.admits(k)}
            check(own==anchors,"independent encoder and decoder context")
            candidates=images(expected,q,anchors)
            for name,modes in MENUS.items():
                m=min(modes,key=lambda m:(len(candidates[m]),m))
                menu_sizes[name]=len(candidates[m])
                if name==codec:
                    response=candidates[m]
                    codec_mode=m if expected else None
            sent_rows=decode_codec(response,widths(plan),file,own)
            check(sent_rows==expected,"lossless network reply")
        for k,row in sent_rows:
            check(file in row and (k not in local or local[k]==row),"row mismatch")
            answer[k]=row
    for k,row in sorted(answer.items()):
        if isinstance(plan,InternPool) or len(row)>4:
            plan.admit(k,row)
    check(len(server.statements)==int(bool(maybe)),"physical SELECT count")
    return {"answer":sorted(answer.items()), "before":initial,"after":resident(plan),
            "local":sorted(local),"uncertain":maybe,"anchors":sorted(anchors),
            "source_filter":LABELS[chosen.code] if maybe else None,"filter_keys":list(chosen.keys),
            "request":packet.hex(),"response":response.hex(),"used":len(packet)+len(response),
            "sql":list(server.statements),"blob":sum(len(v) for _,v in original_rows),
            "sql_rows":[{"source":k,"blob":raw.hex()} for k,raw in original_rows],
            "decoded":[k for k,_ in sent_rows],"candidate_sizes":menu_sizes,"codec_mode":codec_mode}


def replay(records,name,budget,predicate,codec,step=None):
    """For an interactive request only instrument the selected operation, preserving its exact prefix."""
    plan=make(name,budget)
    server=TracedArchive()
    history=[]
    base=0
    views=[]
    totals=Counter()
    try:
        for index,(words,calls) in enumerate(records):
            row=tuple(words)
            history.append(row)
            base+=min(26,(52*len(row)+7)//8)
            server.write(index,row,[])
            plan.write(row)
            check(resident(plan)<=base+budget,"state after write")
            for seq,file in calls:
                gold=[(k,words) for k,words in enumerate(history) if file in words]
                if step is not None and step!=seq:
                    found=lookup(plan,file,server,predicate=="Pushdown",Counter())
                    check(found==gold,"prior query")
                    continue
                view=inspect(plan,file,server,predicate,codec)
                check(view["answer"]==gold and max(view["before"],view["after"])<=base+budget,"prefix oracle or cap")
                view.update(step=seq,file=file,latest=index,base=base,cap=base+budget)
                views.append(view)
                totals.update(sql=len(view["sql"]),blob=view["blob"],request=len(view["request"])//2,
                              response=len(view["response"])//2,wire=view["used"],answers=len(gold))
                if step is not None:
                    return views,totals
        check(step is None,"unknown open")
        check(totals["sql"]==server.finish().get("selects",0),"session SELECT count")
        return views,totals
    finally:
        server.db.close()


def world(sid,step,budget,name,predicate,codec):
    check(sid in inputs() and name in METHODS and budget in (32,128) and
          predicate in PREDICATES and codec in CODECS,"unknown session or policy")
    records=inputs()[sid]
    steps=[seq for _,calls in records for seq,_ in calls]
    check(bool(steps) and (step is None or step in steps),"unknown open")
    index=steps[0] if step is None else step
    view=replay(records,name,budget,predicate,codec,index)[0][0]
    labels=dict.fromkeys(f for words,calls in records for f in [*words, *(q for _,q in calls)])
    displayed={view["file"]} | {f for _,row in view["answer"] for f in row}
    view["labels"]={str(f):"F"+str(n) for n,f in enumerate(labels,1) if f in displayed}
    view.update(session=sid,steps=steps,budget=budget,method=name,predicate=predicate,codec=codec)
    return view
