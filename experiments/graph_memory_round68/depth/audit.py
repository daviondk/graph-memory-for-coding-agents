"""Cross-check every sealed splice and Recall@10 from original gold membership; descriptive selected-tail diagnostics."""
import argparse
from collections import Counter
from statistics import mean
from forecast import HERE,CAL
from prepare_dev import EXP,read,write
from evaluate import loaders,contrast

def main(verify):
    rel,_=loaders()
    calib=read(CAL/"ranks.json.gz")
    predictions=read(HERE/"ranks.json.gz")
    scores=read(HERE/"per-query.json.gz")
    truth=read(EXP/"graph_memory_round63/codenib/source_audit/canonical.json.gz")
    oko=read(EXP/"graph_memory_round67/admission/oko-inputs.json.gz")
    totals={};simple_checks={}
    for tag,panel in predictions.items():
        release={o["sample_id"]:o for o in rel.original(tag)}
        cov=Counter()
        inputs=oko[tag] if tag in oko else read(rel.R64/(tag+"-inputs.json.gz"))
        for q,pred in panel.items():
            raw=calib[tag][q]["orders"];base=release[q]["ranked_files"]
            assert inputs[q]["paths"]==base[:20]
            y=set(truth[q]["gold_files"])
            first=raw["path_history"][:5]
            prefix=set(first)
            for name,order in raw.items():
                merged=pred["orders"]["prefix_"+name]
                old_position={x:i for i,x in enumerate(order)}
                assert merged[:5]==first and all(x not in prefix for x in merged[5:])
                assert sorted(merged)==list(range(20))
                assert [old_position[x] for x in merged[5:]]==sorted(old_position[x] for x in merged[5:])
                assert sum(base[k] in y for k in merged[:10])/len(y)==scores[tag][q]["scores"]["prefix_"+name]["Recall@10"]
                cov["checked_splices"]+=1
            g=pred["orders"]["prefix_learned_graph"]
            p=pred["orders"]["prefix_learned_path"]
            cov["matched_top10_set_changes"]+=set(g[:10])!=set(p[:10])
            cov["fixed_external_anchor_moves_below5"]+=any(base[i] in inputs[q]["anchors"] and g.index(i)!=i for i in range(5,20))
            cov["rows"]+=1
        totals[tag]=dict(cov)
    rows_by_tag=dict(scores)
    runs=("oko1","oko2","oko3")
    rows_by_tag["oko_mean"]={q:dict(repo=row["repo"],scores={m:{k:mean(scores[t][q]["scores"][m][k] for t in runs)
                                    for k in metrics} for m,metrics in row["scores"].items()})
                                 for q,row in scores["oko1"].items()}
    # Additional comparisons for the strongest observed simple strategy. Keeping paired query data
    # identical, rename the left arm accepted by the already registered bootstrap function.
    joint={}
    for tag,rows in rows_by_tag.items():
        adapted={q:dict(repo=r["repo"],scores=dict(r["scores"],prefix_learned_graph=r["scores"]["prefix_history"])) for q,r in rows.items()}
        simple_checks[tag]={m:contrast(adapted,m) for m in ("native","history","path_history","prefix_native")}
        count=Counter()
        r5={}
        def sign(d):
            return "win" if d>1e-12 else "loss" if d< -1e-12 else "tie"
        for q,row in rows.items():
            left=row["scores"]["prefix_history"];right=row["scores"]["native"]
            count[sign(left["Recall@5"]-right["Recall@5"])+"5_"+sign(left["Recall@10"]-right["Recall@10"])+"10"]+=1
            r5[q]=dict(repo=row["repo"],scores={"prefix_learned_graph":{"Recall@10":left["Recall@5"]},
                                                "native":{"Recall@10":right["Recall@5"]}})
        joint[tag]=dict(query_outcomes=dict(count),recall5_vs_native=contrast(r5,"native"))
    output=dict(coverage=totals,descriptive_history_tail_vs_references=simple_checks,selected_vs_native_joint=joint)
    dst=HERE/"audit.json"
    if verify:
        assert read(dst)==output
    else:
        write(dst,output)
    print(totals)
    print(simple_checks["base4"])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
