"""Independent bounded-state examples and invariant checks on every sealed prefix and graded action."""
from collections import Counter
from forecast import HERE, START, choose, update
from shared import read, save


def examples():
    # Most recent file has only a lexical sibling; an older file contains an explicit import.
    fixtures={a:dict(candidates=[[a+"name",2,None,None]],n_bytes=100,ast=True) for a in "ABCDE"}
    fixtures["B"]["candidates"].append(["imported",1,2,1])
    cost=Counter()
    st=START
    for idx in range(5):
        old=st
        st=update(st,[],("read",idx+1),list("ABCDE"),set("ABCDE"),fixtures,cost)
        assert st[2]=="ABCDE"[idx] and old[2]!=st[2]
    assert st[3][2]==tuple("EDCB") and cost["source_bytes_at_cache_miss"]==500
    source, recommendation, comparator, n, rows=choose(st[3][2],st[0],fixtures)
    assert (source,recommendation,comparator,n,rows)==("B","imported","Bname",4,5)
    new=update(st,[],("edit",5),list("ABCDE"),set("ABCDE"),fixtures,cost)
    assert new[2] is None and new[3][2]==tuple("DCB") and new[3][-1]==tuple("DCBA")
    assert st[3][2]==tuple("EDCB")  # An edit on a sibling branch never changes this branch.
    again=update(new,[],("read",5),list("ABCDE"),set("ABCDE"),fixtures,cost)
    assert again[3][2]==tuple("DCB") and cost["eligible_read_events"]==5
    assert choose(("E","B"),{"imported"},fixtures)[:3]==("E","Ename","Ename")
    assert choose(("E",),{"Ename"},fixtures)[:3]==(None,None,None)


def main():
    examples()
    data=read(HERE/"forecasts.json.gz")
    graded=read(HERE/"per-action.json.gz")
    acc=Counter()
    for f,rows in data.items():
        subset={}
        for t,j,i,base,paths,sources,reads,checked,seen,oracle in rows:
            assert len(base)==len(set(base))<=3 and len(paths)==4
            assert (paths[2] is None) == (paths[3] is None)
            assert 0<=reads<=4 and checked>=0 and seen>=len(base)
            for pair in oracle:
                assert set(pair[1])<=set(pair[0]) and set(pair[0]).isdisjoint(base)
            for left,right in zip(oracle[1:],oracle[2:]):
                assert set(left[0])<=set(right[0]) and set(left[1])<=set(right[1])
            for index,horizon in enumerate((0,1,3,3)):
                if paths[index] is not None:
                    assert paths[index] in oracle[horizon][0]
                    if index!=3 and oracle[horizon][1]:
                        assert paths[index] in oracle[horizon][1]
            subset[t,j,i]=(base,paths)
        for q in graded[f]:
            base,p=subset[q["task"],q["section"],q["node"]]
            r=q["ranks"]
            if r["base"]:
                assert len(set(r.values()))==1
            added=[v for m,v in r.items() if m!="base" and v and not r["base"]]
            assert all(v==len(base)+1 for v in added)
            if r["four"]>r["base"] and not r["base"]:
                assert q["reach"]["four"][0]
        acc["issued"]+=len(rows)
        acc["graded"]+=len(graded[f])
    save(HERE/"audit.json",dict(acc))
    print(dict(acc))


if __name__=="__main__":
    main()
