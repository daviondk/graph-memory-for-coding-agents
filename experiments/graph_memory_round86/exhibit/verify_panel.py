"""Independently match every interactive trace to saved production study receipts."""
import gzip
import json
from engine import HERE, METHODS, inputs, replay


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def main():
    root=HERE.parent
    reference=read(root/"pushdown/task_metrics_external.json.gz")
    side=read(root/"sideinfo/standard/task_metrics.json.gz")
    data=inputs()
    assert data==read(root/"external/inputs.json.gz")
    events=views=0
    for sid,records in sorted(data.items()):
        gold=reference["Spring4/"+sid]
        expected=side["Spring4/"+sid]
        events+=gold["reads"]
        for budget in (32,128):
            for name in METHODS:
                for pick,code in (("Global","global"),("Pushdown","pushdown")):
                    es,tot=replay(records,name,budget,pick,"Rows")
                    ref=gold["costs"][str(budget)][name][code]
                    assert len(es)==gold["reads"] and tot["answers"]==gold["answers"]
                    assert all(tot.get(k,0)==ref.get(k,0) for k in ("sql","blob","request","response","wire"))
                    views+=len(es)
                wave,sums=replay(records,name,budget,"Pushdown","Combined")
                ref=expected["by_budget"][str(budget)][name]
                assert sums["sql"]==ref.get("selects",0) and sums["blob"]==ref.get("sql_blob",0)
                assert sums["request"]==ref.get("request",0)
                for menu, arm in (("Control","old"),("Shared","token"),("Standard","relative_zlib"),("Combined","union")):
                    cost=sum(len(e["request"])//2+e["candidate_sizes"].get(menu,0) for e in wave)
                    assert cost==ref.get(arm,0),(sid,budget,name,arm)
                views+=len(wave)
    print("Matched archived measurements for",len(data),"real sessions,",events,"opens and",views,
          "open/plan replays, including all four codec menus.")


if __name__=="__main__":
    main()
