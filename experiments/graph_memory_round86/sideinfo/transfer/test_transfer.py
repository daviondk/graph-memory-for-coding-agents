"""Run the frozen conditional response codecs on the four earlier cross-interface panels."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import evaluate
from routes import inputs
from transfer_io import anon,slug


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--collect",action="store_true")
    modes.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        parser.error("checks require Python without -O")
    r85=HERE.parents[2]/"graph_memory_round85"
    catalog=evaluate.read(r85/"transfer/catalog.json.gz")
    # Earlier archives hash the author spelling. Compare after normalizing the public GitHub names.
    july={anon("project",repo):slug(repo) for repo,task in catalog["july_pairs"]}
    spring={slug(item["repo"]) for item in catalog["selected"].values() if not item["prior_project"]}
    assert not set(july.values()) & spring
    old=evaluate.read(r85/"hybrid/task_metrics.json.gz")
    ledger={}
    for panel,sid,task,project,records in inputs():
        key=panel+"/"+sid
        assert project in july and july[project] not in spring
        data=evaluate.replay(records)
        assert [data["reads"],data["answers"]]==[old[key]["reads"],old[key]["answers"]]
        ledger[key]=dict(panel=panel,task=task,project=project,**data)
    result={panel:evaluate.aggregate([r for r in ledger.values() if r["panel"]==panel])
            for panel in sorted({r["panel"] for r in ledger.values()})}
    result["source_projects"]=len(set(july.values()))
    evaluate.save(HERE/"task_metrics.json.gz",ledger,args.verify)
    evaluate.save(HERE/"results.json",result,args.verify)
    for k,data in result.items():
        if isinstance(data,dict):
            row=data["budgets"]["32"]["InternPool"]
            print(k,data["active"] if "active" in data else data["tasks"],data["reads"],row)
if __name__=="__main__":
    main()
