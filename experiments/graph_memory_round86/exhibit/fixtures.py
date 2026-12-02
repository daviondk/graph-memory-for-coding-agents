"""Identify the first qualifying open in sorted session order for each live comparison."""
import argparse
import json
from engine import HERE, inputs, replay


def cases():
    found={}
    for sid,records in sorted(inputs().items()):
        keep=replay(records,"InternPool",32,"Pushdown","Combined")[0]
        all_rows=replay(records,"InternPool",32,"Global","Rows")[0]
        hybrid=replay(records,"HybridLRU",32,"Pushdown","Rows")[0]
        filtered=replay(records,"InternPool",32,"Pushdown","Rows")[0]
        for agg,gl,h,pr in zip(keep,all_rows,hybrid,filtered):
            step=agg["step"]
            if "filter" not in found and pr["decoded"] and pr["used"] < gl["used"]:
                found["filter"]={"session":sid,"step":step,"budget":32,"method":"InternPool","predicate":"Pushdown","codec":"Rows"}
            if "eviction" not in found and pr["sql"] and not h["sql"] and h["answer"]:
                found["eviction"]={"session":sid,"step":step,"budget":32,"method":"HybridLRU","predicate":"Pushdown","codec":"Rows"}
            cs=agg["candidate_sizes"]
            if "context" not in found and agg["anchors"] and cs["Shared"] < cs["Control"]:
                found["context"]={"session":sid,"step":step,"budget":32,"method":"InternPool","predicate":"Pushdown","codec":"Combined"}
        if len(found)==3:
            return found
    raise ValueError("No matching cases in authorized trace panel")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=cases()
    path=HERE/"scenes.json"
    if args.verify:
        assert json.loads(path.read_bytes())==result
    else:
        path.write_bytes((json.dumps(result,indent=2,sort_keys=True)+"\n").encode())
    print(result)
