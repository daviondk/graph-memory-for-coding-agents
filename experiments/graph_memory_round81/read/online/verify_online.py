"""Verify the frozen prospective replay, sibling isolation and source-level hits."""
from fractions import Fraction
from statistics import mean

from grade_online import ARMS, score
from predict_online import HERE, forecast, load, query_section, receipt_bank


def fixture():
    nodes=[dict(id=i,parent=p,fs=fs) for i,p,fs in [(0,None,[1,2]),(1,0,[]),(2,0,[]),(3,1,[]),(4,2,[])]]
    meta={("x","t"):{(0,i):dict(call=None,prefix=None,search_sha="x") for i in range(5)}}
    def run(own):
        labels={(0,1):own,(0,2):1,(0,3):2,(0,4):1}
        return query_section("x","t",0,nodes,labels,meta)
    a,b=run(2),run(1)
    assert a[1]==b[1] and a[2]==b[2] and a[4]==b[4]
    assert a[3]["rank"]["Leader"][0]==2 and b[3]["rank"]["Leader"][0]==1
    assert a[1]["rank"]==a[2]["rank"]


def verify():
    fixture()
    forecast(True)
    score(True)
    source=receipt_bank()
    pred={(r["family"],r["uid"]):{tuple(v["node"]):v for v in r["rows"]} for r in load(HERE/"predictions.json.gz")}
    scores=load(HERE/"scores.json.gz"); reports=load(HERE/"results.json")
    for mode,traces in scores.items():
        for m in ARMS:
            for k in (1,3):
                counts={}
                for trace in traces:
                    u=trace["uid"]; fam=trace["family"]; ck=fam,u
                    hits=counts.setdefault(u,[])
                    for row in trace["rows"]:
                        node=tuple(row["node"])
                        observed=source[ck][node]
                        hit=observed in pred[ck][node]["rank"][m][:k]
                        assert hit==(0<row["rank_hit"][m]<=k)
                        hits.append(hit)
                expected=reports[mode]["all"]["top"][str(k)]["methods"][m]
                assert sum(len(h) for h in counts.values())==expected["reads"]
                assert sum(sum(h) for h in counts.values())==expected["hits"]
                macro=mean(Fraction(sum(h),len(h)) for h in counts.values() if h)
                assert abs(float(macro)-expected["task_mean"])<1e-12
    print("Every Hit@1 / Hit@3 and macro from numeric source read labels verified; sibling fixture passed.")


if __name__=="__main__":
    verify()
