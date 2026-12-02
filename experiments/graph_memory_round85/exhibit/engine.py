"""Replay one anonymous native session on the placement study's actual SQLite and clients."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/"study-runtime.zip"))
from cache import Cache, decode_memo, take
from compare import InternPool
from layout import Hybrid, restore
from row_storage import CompleteRows, RawPool
from routes import Client
from server import Server

SCHEMES = {"HybridLRU":"PlusByte","PlusBoth":"PlusByte","QueryMemo":"PlusByte","UniformBoth":"UniformParts","RawPool":"Fused","InternPool":"Fused"}
PLANS = tuple(SCHEMES)
BUDGET = 128


class ReceiptServer(Server):
    def __init__(self, mode):
        self.statements = []
        self.returned = []
        super().__init__(mode)

    def _trace(self, statement):
        super()._trace(statement)
        if self.active_query and statement.lstrip().upper().startswith("SELECT"):
            self.statements.append(statement)

    def query(self, q):
        rows = super().query(q)
        self.returned.extend((int.from_bytes(key,"big"),key.hex(),body.hex()) for key,body in rows)
        return rows


def new_state(name):
    if name=="QueryMemo":
        return Cache(name,BUDGET)
    if name=="RawPool":
        return RawPool(BUDGET)
    if name=="InternPool":
        return InternPool(BUDGET)
    if name=="HybridLRU":
        return Hybrid("LRU")
    return CompleteRows(SCHEMES[name],BUDGET)


def resident(name, state):
    if name=="HybridLRU":
        image=state.serialize()
        retained,sketches=restore(image,state.widths)
        if retained!=state.unpack() or sketches!=state.sketches:
            raise RuntimeError("standalone hybrid image does not reproduce state")
        full=[k for k,_ in retained]
        small=[k for k,code in enumerate(sketches) if code is not None and state.widths[k]<=4]
        partial=[k for k,code in enumerate(sketches) if code is not None and state.widths[k]>4]
        is_dict=bool(state.image) and state.image[0]==1
        count=take(state.image,1)[0] if is_dict else 0
        return dict(bytes=len(image),sources=full+small,queries=[],partial=partial,
                    encoding="dictionary" if is_dict else "raw",dictionary_entries=count)
    if name in ("RawPool","InternPool"):
        is_dict = name=="InternPool" and bool(state.image) and state.image[0]==1
        count = take(state.image,1)[0] if is_dict else 0
        return dict(bytes=len(state.image),sources=[key for key,body in state.unpack()],queries=[],
                    encoding="dictionary" if is_dict else "raw",dictionary_entries=count)
    small = list(state.client.small)
    if name=="QueryMemo":
        return dict(bytes=len(state.meta)+sum(map(len,state.client.codes)),sources=small,
                    queries=[q for q,rows in decode_memo(state.meta)])
    return dict(bytes=len(state.directory)+sum(map(len,state.client.codes)),
                sources=small+state.detail(),queries=[])


def replay(records,stop=None):
    states = {k:new_state(k) for k in PLANS}
    servers = {k:ReceiptServer(SCHEMES[k]) for k in PLANS}
    writers = {k:Client(SCHEMES[k]) for k in PLANS}
    output = []
    seen = []
    base = 0
    try:
        for index,(words,calls) in enumerate(records):
            words = tuple(words)
            seen.append(words)
            for name in PLANS:
                servers[name].write(index,words,writers[name].write(words,replies=True))
                states[name].write(words)
            base += min(26,(52*len(words)+7)//8)
            for step,q in calls:
                answers = [(k,w) for k,w in enumerate(seen) if q in w]
                plans = {}
                for name in PLANS:
                    state,db = states[name],servers[name]
                    before = resident(name,state)
                    db.statements.clear()
                    db.returned.clear()
                    found = state.read(q,db)
                    if found!=answers:
                        raise RuntimeError("archive answer mismatch")
                    after = resident(name,state)
                    if max(before["bytes"],after["bytes"])>base+BUDGET:
                        raise RuntimeError("persistent cache cap")
                    blob = sum(len(hexbody)//2 for _,_,hexbody in db.returned)
                    keys = sum(len(hexkey)//2 for _,hexkey,_ in db.returned)
                    selects = len(db.statements)
                    assert selects<=1 and keys==8*len(db.returned)
                    plans[name] = dict(before=before,after=after,selects=selects,blob=blob,keys=keys,
                                       exchange=16*selects+keys+blob, sql=list(db.statements),
                                       returned=[dict(source=k,key=key,blob=h) for k,key,h in db.returned])
                output.append(dict(step=step,q=q,source=index,base=base,cap=base+BUDGET,
                                   answer=[dict(source=k,words=list(w)) for k,w in answers],plans=plans))
                if step==stop:
                    return output
        return output
    finally:
        for db in servers.values():
            db.db.close()


CASES = {"memo":("fixture.json","focus","Reuse a search","QueryMemo"),
         "sketch":("contrast.json","sketch","Check missing lists","HybridLRU"),
         "dictionary":("contrast.json","dictionary","Fit every list","HybridLRU")}


def fixture(case="memo"):
    return json.loads((HERE/CASES[case][0]).read_text(encoding="utf-8"))


def aliases(records):
    result = {}
    for words,calls in records:
        for q in list(words)+[q for _,q in calls]:
            if q not in result:
                result[q] = f"F{len(result)+1}"
    return result


def world(step=None,plan="PlusBoth",case="memo"):
    if case not in CASES:
        raise ValueError("Unknown example")
    data = fixture(case)
    if plan not in PLANS:
        raise ValueError("Unknown placement policy")
    if step is None:
        step = data[CASES[case][1]]
    steps = [(s,q) for words,calls in data["records"] for s,q in calls]
    if not any(s==step for s,q in steps):
        raise ValueError("Unknown observed Read")
    names = aliases(data["records"])
    w = replay(data["records"],step)[-1]
    assert w["step"]==step
    chosen = w["plans"][plan]
    numbered = {k:dict(step=s,file=names[q]) for k,(s,q) in enumerate(steps)}
    return dict(focus=data[CASES[case][1]],earlier=data.get("earlier"),case=case,
                cases=[dict(key=k,label=v[2],plan=v[3]) for k,v in CASES.items()],sid=data["sid"],plan=plan,
                file=names[w["q"]],step=step,query=str(w["q"]),source=w["source"],cap=w["cap"],base=w["base"],
                steps=list(numbered.values()),modes=list(PLANS),selected=chosen,
                comparison=[dict(name=k,selects=v["selects"],rows=len(v["returned"]),blob=v["blob"],
                                 keys=v["keys"],exchange=v["exchange"],used=v["before"]["bytes"])
                            for k,v in w["plans"].items()],
                answer=[dict(source=r["source"],files=[names[q] for q in r["words"]],
                             ids=[str(q) for q in r["words"]]) for r in w["answer"]],
                cached_files=[names[q] for q in chosen["before"]["queries"]],
                after_files=[names[q] for q in chosen["after"]["queries"]])
