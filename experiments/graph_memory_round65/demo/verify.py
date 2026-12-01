"""Replay all untouched rankings and every withdrawal subset against the frozen experiment."""
import argparse
from contextlib import closing
import gzip
from itertools import combinations
import json
from hashlib import sha256
from pathlib import Path
import sys
import serve

HERE=Path(__file__).resolve().parent
OLD=HERE.parent/"issue_read"
sys.path.insert(0,str(OLD))
import predict as original

def run():
    ranks=original.read(OLD/"ranks.json.gz")
    obs=original.read(OLD/"observations.json.gz")
    old_tree=original.read(original.OLD/"article-source.json.gz")["rows"]
    grade=original.read(OLD/"per_query.json.gz")
    full=0;subsets=0;cross=0
    with closing(serve.connection()) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        assert sorted(x["id"] for x in serve.tasks(db))==sorted(ranks)
        for q,row in ranks.items():
            first=row["native_paths"][0];tree=set(row["native_paths"])
            listing=serve.inspect(db,q,"native",set(),False)
            assert "evaluation" not in listing and not any("target" in m for m in listing["order"])
            mapping={a["path"]:a["id"] for a in listing["imports"]}
            assert listing["base"]==row["base"] and listing["sha256"]==obs[q].get("sha256") and list(mapping)==row["imports"]
            for mode in serve.MODES:
                shown=serve.inspect(db,q,mode,set(),True)
                assert [v["path"] for v in shown["order"]]==original.expand(row,mode)
                assert {v["path"] for v in shown["evaluation"]["targets"]}==set(grade[q]["gold"])
                assert shown["evaluation"]["found"]/shown["evaluation"]["gold"]==grade[q]["grade"][mode]["Recall@5"]
                full+=1
            universe=set(mapping)
            for k in range(len(universe)+1):
                for excluded in combinations(sorted(universe),k):
                    active=[p for p in mapping if p not in excluded]
                    weights,_=original.neighborhood(active,old_tree[q]["past"],tree,first)
                    expected=original.rerank(row["native_paths"],active,weights)
                    out=serve.inspect(db,q,"direct_history",{mapping[p] for p in excluded},False)
                    assert [m["path"] for m in out["order"]]==expected
                    assert {v["path"]:v["weight"] for v in out["order"] if v["weight"]}==weights
                    if out["delta"]["full"]["entered"]:cross+=1
                    subsets+=1
        schema={name:db.execute("SELECT COUNT(*) FROM "+name).fetchone()[0] for name in
                ("task","file","candidate","dependency","slot","episode","member","target")}
        assert db.execute("SELECT count(*) FROM task WHERE observation='ok'").fetchone()[0]==68
    return dict(database_sha256=sha256((HERE/"evidence.sqlite").read_bytes()).hexdigest(),tables=schema,
                unmodified_full_rankings=full,withdrawal_subsets_checked=subsets,changed_top5_vs_all_imports=cross)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=run()
    if args.verify:assert facts==json.loads((HERE/"check.json").read_text())
    else:(HERE/"check.json").write_text(json.dumps(facts,indent=2,sort_keys=True)+"\n","utf8",newline="\n")
    print(facts)
