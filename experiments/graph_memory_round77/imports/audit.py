"""Verify parsing on known examples, causal branching, anonymous fixtures and earned hits."""
from collections import Counter
import re
from forecast import START, advance, project as replay, recommend
from imports import project
from shared import HERE, anon, read, save


def examples():
    anchor="pack/alpha.py"
    source=b"""from .first import value as alias
from . import second as alternate
from pack.third import base
import pack.fourth as fourth
from other import unrelated
from pack.child import nested
def apply():
    return alias+alias+alias+alternate+base+fourth.x
"""
    children=[anchor,"pack/first.py","pack/second.py","pack/third.py","pack/fourth.py",
              "pack/new.py","pack/passwords.py"]
    rows, parsed=project(anchor,source,children)
    by_hash={r[0]:r[2:] for r in rows}
    assert parsed and by_hash[anon("pack/first.py")]==[3,1]
    assert by_hash[anon("pack/second.py")]==[1,2] and by_hash[anon("pack/third.py")]==[1,3]
    assert by_hash[anon("pack/fourth.py")]==[1,4] and by_hash[anon("pack/new.py")]==[None,None]
    assert anon("pack/passwords.py") not in by_hash
    broken, parsed=project(anchor,b"def broken(",children)
    assert not parsed and all(r[2] is None for r in broken)
    features={anon(anchor):dict(candidates=rows,ast=True)}
    aliases=[anon(anchor),anon("pack/first.py"),anon("pack/third.py")]
    allowed={aliases[0]}
    search=advance(START,[1],None,aliases,allowed)
    assert recommend(search,features)[0]=="no_confirmed_read"
    one=advance(search,[],("read",1),aliases,allowed)
    assert recommend(one,features)[-1][0]==aliases[1]
    hidden=advance(one,[2],None,aliases,allowed)
    assert aliases[1] not in recommend(hidden,features)[-1]
    bad=advance(hidden,[],("edit",1),aliases,allowed)
    assert recommend(bad,features)[0]=="previously_edited"
    reread=advance(bad,[],("read",1),aliases,allowed)
    assert recommend(reread,features)[0]=="previously_edited"
    assert recommend(advance(one,[],("read",3),aliases,allowed),features)[0]=="outside_source_scope"
    src=dict(nodes=[dict(id=0,parent=None,fs=[]),dict(id=1,parent=0,fs=[]),
                    dict(id=2,parent=0,fs=[]),dict(id=3,parent=1,fs=[]),dict(id=4,parent=2,fs=[])])
    names=dict(trace_status="ok",alias=aliases,python_reads=list(allowed))
    def run(y):
        out={}
        replay("moatless",src,y,names,features,lambda _,i,row:out.update({i:row}))
        return out
    before=run({"0":["read",1]})
    after=run({"0":["read",1],"1":["edit",1]})
    assert {i for i in before if before[i]!=after[i]}=={3}


def main():
    examples()
    data=read(HERE/"neighbours.json.gz")
    preds=read(HERE/"predictions.json.gz")
    detail=read(HERE/"per-action.json.gz")
    aliases=read(HERE/"aliases.json.gz")
    def token(s):
        return bool(re.fullmatch(r"[a-f0-9]{24}",s))
    for f, tasks in aliases.items():
        for key, names in tasks.items():
            assert token(key) and all(token(s) for s in names["alias"])
            assert set(names["python_reads"])<=set(names["alias"])
    count=Counter()
    for q,tree in data.items():
        assert token(q)
        for anchor,stub in tree.items():
            assert token(anchor) and re.fullmatch(r"[a-f0-9]{40}",stub["blob_sha1"])
            files=[v[0] for v in stub["candidates"]]
            assert all(token(p) for p in files) and len(set(files))==len(files) and anchor not in files
            count["anchors_checked"]+=1
    for f, records in preds.items():
        maps={}
        for q,j,i,status,anchor,keep,extra in records:
            table=data[q].get(anchor,{}).get("candidates",[])
            assert keep >> len(table)==0
            included=set(k for k in range(len(table)) if keep & 1<<k)
            if included:
                lex=min(included,key=lambda k:(-table[k][1],k))
                h=min(included,key=lambda k:table[k][0])
                imports=[k for k in included if table[k][2] is not None]
                best=min(imports,key=lambda k:(-table[k][2],table[k][3],k)) if imports else lex
                first=min(imports,key=lambda k:(table[k][3],k)) if imports else lex
                assert [table[k][0] for k in (best,lex,h,first)]==extra
            else:
                assert extra==[None]*4
            maps[q,j,i]=extra
        count["all_prefixes_checked"]+=len(maps)
        for row in detail[f]:
            key=row["task"],row["section"],row["node"]
            proposal=maps[key]
            if not row["reachable_sibling"]:
                assert len(set(row["ranks"].values()))==1
            if not row["n_imports"]:
                assert proposal[0]==proposal[1]==proposal[3]
            if row["ranks"]["decay"]:
                assert len(set(row["ranks"].values()))==1
            count["all_action_invariants"]+=1
    save(HERE/"audit.json",dict(count))
    print(dict(count))


if __name__=="__main__":
    main()
