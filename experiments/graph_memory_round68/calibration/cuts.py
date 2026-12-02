"""Descriptive decomposition after grading, preserving the original fixed policies."""
import argparse
from collections import defaultdict
from statistics import mean
from prepare_dev import HERE,read,write

def main(verify):
    raw=read(HERE/"per-query.json.gz");out={}
    for tag,panel in raw.items():
        cuts=defaultdict(list)
        for q,r in panel.items():
            ds=r["scores"]["learned_graph"]["Recall@5"]-r["scores"]["learned_path"]["Recall@5"]
            cuts[r["kind"]].append((ds,r["changed_top5"]));cuts["graph_present" if r["has_graph"] else "no_positive_graph"].append((ds,r["changed_top5"]))
        out[tag]={k:dict(n=len(v),delta=mean(x for x,_ in v),wins=sum(x>1e-12 for x,_ in v),
                            losses=sum(x< -1e-12 for x,_ in v),changed_top5=sum(c for _,c in v)) for k,v in cuts.items()}
    dst=HERE/"cuts.json"
    if verify:
        assert out==read(dst)
    else:
        write(dst,out)
    print(out["base4"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
