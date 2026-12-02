"""Descriptive decomposition after grading: sparse historical support and signal ablation."""
from collections import Counter
import argparse
from cohort import HERE,read,write
from grade import paired

def main(verify):
    out={}
    for root in (HERE,HERE/"multi"):
        score=read(root/"per-issue.json.gz");ranks=read(root/"ranks.json.gz");labels=read(root/"labels.json.gz")["rows"]
        C=Counter()
        for q,row in ranks.items():
            orders=row["orders"];a=row["anchor"]
            C["resolved_anchor_in_both_pool_and_gold"]+=int(a in row["paths"] and a in labels[q]["gold"])
            for other in ("native","history","path","path_history","locked_native"):
                for k in (5,10):
                    left=orders["locked_history"][:k];right=orders[other][:k]
                    C[f"changed_set_at_{k}_vs_{other}"]+=set(left)!=set(right)
                    C[f"changed_order_at_{k}_vs_{other}"]+=left!=right
            if q not in score:
                continue
            loss=score[q]["scores"]["locked_history"]["Recall@10"]<score[q]["scores"]["path_history"]["Recall@10"]
            C["primary_losses_without_graph_support"]+=loss and not score[q]["positive_edges"]
            C["primary_losses_with_anchor_outside_gold"]+=loss and not score[q]["anchor_is_gold"]
        contrasts={}
        for left,right in (("path_history","path"),("history","native"),("path_history","path_reassigned"),("path_history","native")):
            contrasts[left+"-"+right]={k:paired(score,left,right,k) for k in ("Recall@5","Recall@10")}
        out[root.name]=dict(counts=dict(C),contrasts=contrasts)
    dst=HERE/"diagnostics.json"
    if verify:
        assert read(dst)==out
    else:
        write(dst,out)
    print(out["multi"]["contrasts"]["path_history-path"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");main(cli.parse_args().verify)
