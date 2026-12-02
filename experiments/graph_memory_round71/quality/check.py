"""Independent fixed-order and relevance audit. Original trace extraction gets synthetic event tests."""
import json
import math
from collections import Counter
from common import FIELDS, HERE, pins, read, save
from graph import observations


def extraction_test():
    def event(who, key, b):
        return dict(type=who,message={"id":key,"content":[b]})
    def action(i, name, args=None, group=None):
        return event("assistant",group or str(i),dict(id=str(i), type="tool_use", name=name, input=args or {}))
    def receipt(i, content, err=False):
        return event("user","r"+str(i),dict(type="tool_result",tool_use_id=str(i),is_error=err,content=content))
    def readfile(i,name,group=None):
        return action(i,"Read",{"file_path":"/testbed/"+name+".py"},group)
    def obs(events):
        stats=Counter()
        blob=b"\n".join(json.dumps(e).encode() for e in events)
        return observations(blob,stats),stats
    initial=[action(1,"Bash"),receipt(1,"Exit code 7\nAlphaCrash")]
    # The next successful Read exposes both its path and its declared name.
    events = initial+[readfile(2,"bravo"),receipt(2,"1→def charlie(arg):")]
    links,_=obs(events)
    assert len(links)==1 and "alphacrash" in links[0][0] and {"bravo","charlie"}<=links[0][1]
    # Explicit error markers on a non-Bash tool, multiple siblings in the first eligible round.
    group=[readfile(2,"bravo","m"),readfile(3,"delta","m"),receipt(3,"1\tpass"),receipt(2,"1\tpass")]
    ls,stats=obs([action(1,"Grep"),receipt(1,"AlphaCrash",True)]+group)
    assert {"bravo","delta"}<=ls[0][1] and stats["individual_links"] == 2
    # Sibling/completely overlapping actions precede the failure receipt and cannot be successors.
    for seq in ([action(1,"Bash",group="G"),readfile(2,"bravo","G"),receipt(1,"Exit code 1"),receipt(2,"1\tpass")],
                [action(1,"Bash"),readfile(2,"bravo"),receipt(1,"Exit code 1"),receipt(2,"1\tpass")],
                initial+[readfile(2,"bravo"),receipt(2,"No numbered content")],
                initial+[readfile(2,"bravo"),receipt(2,"1\tpass"),receipt(2,"1\tpass")],
                initial+[action(2,"Read",{"file_path":"/tmp/bravo.py"}),receipt(2,"1\tpass")],
                [action(1,"Bash"),receipt(1,"Exit code 0")]+group):
        assert obs(seq)[0]==[]
    for length, expected in [(4,True),(5,False)]:
        middle=[e for i in range(10,10+length) for e in (action(i,"LS"),receipt(i,"ok"))]
        assert bool(obs(initial+middle+[readfile(2,"bravo"),receipt(2,"1\tpass")])[0]) == expected
    # Earlier nonfailed same-tool predecessor may supply the control anchor.
    ls,_=obs([action(5,"Bash"),receipt(5,"ok"),readfile(6,"omega"),receipt(6,"1\tpass")] + events)
    assert "omega" in ls[0][2] and "bravo" not in ls[0][2]
    # A confirmed replacement may furnish the first visible successor as well.
    ls,_=obs(initial+[action(9,"Edit",{"file_path":"/testbed/zulu.py","old_string":"x","new_string":"def lima():"}),receipt(9,"ok")])
    assert {"zulu","lima"}<=ls[0][1]


def independent_scores(edges, ldf, rdf):
    candidates = {f:set() for f in FIELDS}
    first = set(a for l,_,_ in edges for a in l)
    second = set(b for _,r,_ in edges for b in r)
    candidates["flattened"] = {(a,b) for a in first for b in second}
    for i,(l,r,c) in enumerate(edges):
        for f, target in [("linked",r),("matched_success",c),("rewired",edges[(i+1)%len(edges)][1])]:
            candidates[f].update((a,b) for a in l for b in target)
    return {f:max((math.log(301/(1+ldf[a]))*math.log(301/(1+rdf[b])) for a,b in pairs if a!=b),default=0) for f,pairs in candidates.items()}


def main():
    extraction_test()
    seal=read(HERE/"prediction-seal.json")
    assert pins(seal)==seal
    projections=read(HERE/"projection.json.gz")
    ranks={r["target"]:r for r in read(HERE/"predictions.json.gz")}
    gold=read(HERE/"labels.json.gz")["targets"]
    per=read(HERE/"per-target.json.gz")
    results=read(HERE/"results.json")
    checks=Counter()
    diag=Counter()
    counts=Counter()
    for p in projections:
        t=p["target"]
        row=ranks[t]
        arm_scores={doc:independent_scores(e,p["leftdf"],p["rightdf"]) for doc,e in p["edges"].items()}
        assert arm_scores == row["scores"]
        checks["document_scores"]+=len(arm_scores)*len(FIELDS)
        for arm,rank in row["arms"].items():
            assert len(rank)==len(set(rank))==10 and rank[5:]==p["baseline"][5:] and set(rank[:5])==set(p["baseline"][:5])
            carrier=p["baseline"].copy()
            if arm.startswith("qwen"):
                carrier.remove(p["reader"])
                carrier.insert(0,p["reader"])
            field=arm.partition("_")[2]
            if field:
                order=sorted(carrier[:5],key=lambda d:-arm_scores[d][field])
                if arm_scores[order[0]][field]>arm_scores[order[1]][field]:
                    carrier.remove(order[0])
                    carrier.insert(0,order[0])
            assert carrier==rank
            hits=[i+1 for i,d in enumerate(rank) if d in gold[t]["positive"]]
            assert min(hits,default=0)==per[t][arm]
            counts[p["panel"],arm]+=int(1 in hits)
            checks["rank_and_grade_lists"]+=1
        if p["panel"]=="lite":
            base=row["arms"]["qwen"][0]
            linked=row["arms"]["qwen_linked"][0]
            if base!=linked:
                signals=[("both_wrong",base not in gold[t]["positive"] and linked not in gold[t]["positive"]),
                         ("both_correct",base in gold[t]["positive"] and linked in gold[t]["positive"]),
                         ("only_carrier",base in gold[t]["positive"] and linked not in gold[t]["positive"]),
                         ("only_linked",base not in gold[t]["positive"] and linked in gold[t]["positive"])]
                for k,v in signals:
                    diag[k]+=int(v)
            diag["at_least_one_correct"]+=int(bool({base,linked} & set(gold[t]["positive"])))
            if base not in gold[t]["positive"] and set(row["arms"]["qwen"][:5])&set(gold[t]["positive"]):
                diag["eligible_recoveries"]+=1
    for (p,a),v in counts.items():
        assert v==results[p]["metrics"][a]["hit1"]
    save(HERE/"audit.json",dict(**checks,disagreement_lite_qwen_linked=dict(diag),synthetic_checks="passed",
                                result_hashes=pins(["results.json","labels.json.gz","per-target.json.gz"])))
    print(checks,diag)


if __name__=="__main__":
    main()
