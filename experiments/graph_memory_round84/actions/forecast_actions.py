"""Replay block-causal read transitions and seal one common set of recommendations."""
import argparse
from collections import Counter, deque
import struct

from extract_actions import HERE, OLD, digest, get, put, require
import predict as previous

EDGE=struct.Struct("<IQQ")
WIRE=previous.WIRE+16*EDGE.size
ARMS=("NextGivenRead","Window2","Marginal","LastSuccessor","OverlapSuffix","MRU",
      "LastQuery","FreshGate","LastError","FreqRec")
require(WIRE==1800,"snapshot budget")


def encode(q,r,edges):
    buf=previous.encode(q,r)+bytearray(16*EDGE.size)
    for i,edge in enumerate(edges):
        EDGE.pack_into(buf,previous.WIRE+EDGE.size*i,*edge)
    return buf


def modal(rows):
    counts=Counter(x for _,_,x in rows)
    return max((x for _,_,x in rows),key=counts.__getitem__)


def recommend(wire):
    require(len(wire)==WIRE,"fixed wire size")
    core=wire[:previous.WIRE]
    q,r=previous.decode(core)
    _,old,details=previous.propose(core)
    old=dict(zip(previous.ARMS,old,strict=True))
    edges=[e for e in EDGE.iter_unpack(wire[previous.WIRE:]) if e[2]]
    order=list(dict.fromkeys([x for _,xs in q for x in xs]+[x for _,x,_ in r]+
                             [x for _,a,b in edges for x in (b,a)]))
    fresh=bool(details[3])
    recent=r[0][1] if r else 0
    win2=previous.vote(q[:2]) if fresh else recent
    same=[e for e in edges if e[1]==recent] if recent and not fresh else []
    heads=[modal(same) if same else win2,win2,modal(edges) if same else win2,same[0][2] if same else win2]
    heads.extend(old[a] for a in ARMS[4:])
    fallback=order[0] if order else 0
    heads=[h or fallback for h in heads]
    return order,heads,[len(q),len(r),len(edges),int(fresh),len(same)]


def audit_histories(blocks):
    """Relational prefix reconstruction independent of the streaming snapshot updates."""
    searches=sorted([(end,ids) for _,_,rs in blocks for end,s,ids in rs if not s],reverse=True)
    reads=sorted([(end,s,x) for _,_,rs in blocks for end,s,x in rs if s],reverse=True)
    head_at,source_at={},{}
    for cut,starts,_ in blocks:
        if not starts:
            continue
        last_q=next(((end,xs[0]) for end,xs in searches if end<cut),(-1,0))
        last_r=next(((end,x) for end,_,x in reads if end<cut),(-1,0))
        head_at.update((s,last_q[1]) for s in starts)
        if last_r[0]>last_q[0]:
            source_at[starts[0]]=last_r[1]
    full_r=[(end,x,head_at[s]) for end,s,x in reads]
    full_e=[(end,source_at[s],x) for end,s,x in reads if s in source_at]
    def at(cut):
        return tuple([row for row in table if row[0]<cut][:limit]
                     for table,limit in ((searches,8),(full_r,8),(full_e,16)))
    return at


def audit_choice(q,r,edges,order,heads,meta):
    prior=previous.propose(previous.encode(q,r))
    previous.validate(q,r,prior)
    fresh=bool(q and (not r or q[0][0]>r[0][0]))
    anchor=r[0][1] if r and not fresh else 0
    matches=[edge for edge in edges if edge[1]==anchor]
    require(meta==[len(q),len(r),len(edges),int(fresh),len(matches)],"edge filters")
    pool=list(dict.fromkeys(prior[0]+[v for _,a,b in edges for v in (b,a)]))
    require(order==pool,"candidate pool")
    def best(edgeset):
        endpoints={b for _,_,b in edgeset}
        return max(endpoints,key=lambda x:(sum(t==x for _,_,t in edgeset),max(end for end,_,t in edgeset if t==x)))
    base=prior[1][previous.ARMS.index("MRU")] if not fresh else previous.vote(q[:2])
    require(heads[:4]==([best(matches),base,best(edges),matches[0][2]] if matches else [base]*4),"graph ranking")
    for ix,a in enumerate(ARMS[4:],4):
        require(heads[ix]==prior[1][previous.ARMS.index(a)],"control ranking")
    for ranking in previous.rankings(order,heads):
        require(len(set(ranking))==len(ranking)==min(3,len(order)) and set(ranking)<=set(order),"read slots")


def session(blocks):
    queries,reads,edges=deque(maxlen=8),deque(maxlen=8),deque(maxlen=16)
    last_head,seed={},{}
    at=audit_histories(blocks)
    output=[]
    for cut,starts,receipts in blocks:
        if starts:
            require(at(cut)==(list(queries),list(reads),list(edges)),"strict prefix")
            order,heads,meta=recommend(encode(queries,reads,edges))
            audit_choice(list(queries),list(reads),list(edges),order,heads,meta)
            output.append([cut,starts,order[:3],heads,len(order),meta])
            search_head=queries[0][1][0] if queries else 0
            last_head.update((s,search_head) for s in starts)
            if reads and (not queries or reads[0][0]>queries[0][0]):
                seed[starts[0]]=reads[0][1]
        for end,start,value in receipts:
            if start:
                reads.appendleft((end,value,last_head[start]))
                if start in seed:
                    edges.appendleft((end,seed[start],value))
            else:
                queries.appendleft((end,value))
    return output


def freeze(verify):
    src=get("source.json")
    require(all(digest(HERE/f)==h for f,h in src["files"].items()),"input seal")
    bank=get("inputs.json.gz")
    data={sid:session(rows) for sid,rows in sorted(bank.items())}
    put("forecasts.json.gz",data,verify)
    files=("PROTOCOL_RU.md","extract_actions.py","source.json","inputs.json.gz","targets.json.gz","roster.json.gz",
           "forecast_actions.py","forecasts.json.gz")
    put("seal.json",dict(files={f:digest(HERE/f) for f in files},r83_feature_code=digest(OLD/"predict.py"),
                         methods=ARMS,wire_bytes=WIRE),verify)
    print("sealed",len(data),"sessions",sum(len(starts) for rs in data.values() for _,starts,*_ in rs),"read starts")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    freeze(cli.parse_args().verify)
