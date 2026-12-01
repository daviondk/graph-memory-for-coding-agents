"""Independent extraction fixtures and consistency checks for the released anonymous comparisons."""
import gzip
import json
from catalog import HERE, digest
from ranking import imports, declarations, prepare, features, orders
from observations import extract


def fixture():
    paths={"t/main.py","t/util.py","pack/core/__init__.py","src/pack/m.py","lib/mod.py","not_in_view.py","t/sibling.py"}
    body="1\tfrom . import util\n2\tfrom pack import (\n3\t    m,\n4\t)\n5\timport mod as mm\noutput: import not_in_view\n8\tfrom pack.core import invisible"
    expected=["t/util.py","src/pack/m.py","lib/mod.py","pack/core/__init__.py"]
    assert imports("t/main.py",body,paths)==expected
    assert imports("t/main.txt",body,paths)==[]
    assert imports("t/main.py","1\tfrom . import (\n3\t util)",paths)==[]
    assert imports("t/main.py","1\t# import mod\n2\timport missing",paths)==[]
    ids={p:i for i,p in enumerate(sorted(paths))}
    q=prepare("t/main.py",body,["t/sibling.py","t/main.py"],paths,ids,{p:features(p) for p in paths})
    rank=orders(q)
    assert rank[2][0]==rank[3][0]==ids["t/sibling.py"]
    assert set(rank[3][1:3]).issubset({ids[p] for p in expected})
    assert not set(q["placebo"]) & set(q["edges"])
    rows=[]
    def use(mid,tid,path):
        rows.append(dict(type="assistant",message=dict(id=mid,content=[dict(type="tool_use",name="Read",id=tid,input=dict(file_path=path))])))
    def ret(tid,s,bad=False):
        rows.append(dict(type="user",message=dict(content=[dict(type="tool_result",tool_use_id=tid,content=s,is_error=bad)])))
    use("a","u","/job/testbed/t.py");ret("u","1\timport first")
    use("b","v","/job/testbed/t.py");ret("v","1\timport later")
    use("c","w","/job/testbed/zz.py");ret("w","1\tfalse-positive",True)
    use("d","p","/job/testbed/x.py");use("d","q","/job/testbed/y.py");ret("q","1\timport y");ret("p","1\timport x")
    use("e","r","/job/testbed/y.py");ret("r","1\timport end")
    assert extract(b"\n".join(json.dumps(r).encode() for r in rows))==[[("t.py","1\timport first")],[("y.py","1\timport end")]]


def main():
    fixture()
    rr=json.load(gzip.open(HERE/"ranks.json.gz","rt"))
    z=json.loads((HERE/"results.json").read_bytes())
    for name in ("all","novel","repeat"):
        rows=[r for r in rr if name=="all" or (name=="novel")==r["novel"]]
        s=z["scopes"][name]
        assert s["n"]==len(rows)
        for i,k in enumerate(z["rules"]):
            vals=[r["ranks"][i] for r in rows]
            for cutoff in (1,3,5):
                assert abs(s["means"][k]["hit"+str(cutoff)]*len(rows)-sum(0<v<=cutoff for v in vals))<1e-8
            assert abs(sum(1/v for v in vals if v)/len(rows)-s["means"][k]["mrr"])<1e-10
    assert len({(r["session"],r["episode"],r["step"]) for r in rr})==len(rr)
    print("PASS import visibility, relative/absolute packages, first receipt, exclusions, frozen rankings and raw metrics",len(rr))


if __name__=="__main__":
    main()
