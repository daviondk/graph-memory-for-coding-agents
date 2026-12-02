"""Independent whole-event deletion and minimum-cardinality check using the original Fraction-based R63 code."""
import argparse
from collections import Counter
from itertools import combinations
from math import comb
from forecast import HERE,inputs
from rank import build_row,read,write

MODES=("native","path","history","path_history")

def verify_row(q,row,receipt):
    grouped={sha for hist in row["events"] for sha,_,_ in hist}
    positive=sorted({sha for hist in row["events"] for sha,_,indices in hist if indices})
    assert positive==receipt["ids"] and len(grouped)-len(positive)==receipt["empty_events"]
    all_mask=(1<<len(positive))-1;bits={sha:1<<i for i,sha in enumerate(positive)}
    scores={}
    def rank(mask):
        if mask not in scores:
            clipped=[[item for item in hist if bits.get(item[0],0)&mask] for hist in row["events"]]
            r,_=build_row(q,dict(row,events=clipped))
            scores[mask]={m:r[m] for m in MODES}
        return scores[mask]
    ref=rank(all_mask);assert ref==receipt["full_orders"]
    counter=Counter();full_masks=[0]+[bits.get(sha,0) for sha in sorted(grouped)]
    for depth in (5,10):
        for name,proj in receipt["cutoffs"][str(depth)].items():
            mask=sum(1<<i for i in proj["kept"])
            assert rank(mask)==proj["orders"]
            checks=Counter();errors=Counter();set_errors=Counter()
            for j,rem in enumerate(full_masks):
                for m in MODES:
                    field=("base/" if j==0 else "withdraw/")+m
                    pred=rank(mask&~rem)[m][:depth];target=rank(all_mask&~rem)[m][:depth]
                    checks[field]+=1
                    if pred!=target:
                        errors[field]+=1
                    if set(pred)!=set(target):
                        set_errors[field]+=1
            got=proj["contract"]
            assert dict(checks)==got["checks"] and dict(errors)==got["order_errors"] and dict(set_errors)==got["set_errors"]
            counter["contract_cells"]+=sum(checks.values())
            arms=MODES if name=="all_controls" else ("path_history",)
            withdraw=list(set(full_masks)) if name=="all_controls" else [0]
            forced=[bit for bit in bits.values() if bit in withdraw and any(rank(all_mask&~bit)[m][:depth]!=ref[m][:depth] for m in arms)]
            necessary=sum(forced)
            assert all(mask&bit for bit in forced) and len(forced)==proj["proof"]["required"]
            # This release has at most 11 positive atoms per task. Check every possible smaller size.
            remaining=sorted(set(bits.values())-set(forced))
            assert len(remaining)<=12 and proj["proof"]["exact"]
            for n in range(mask.bit_count()-len(forced)):
                for tail in combinations(remaining,n):
                    alt=necessary|sum(tail)
                    counter["smaller_subsets_tested"]+=1
                    assert any(rank(alt&~rem)[m][:depth]!=rank(all_mask&~rem)[m][:depth] for rem in withdraw for m in arms)
            counter["certified_minima"]+=1
    counter["original_r63_subset_evaluations"]+=len(scores)
    return counter

def main(verify):
    report={}
    for tag,panel in inputs().items():
        ranks=read(HERE/(tag+"-ranks.json.gz"));out=Counter()
        for q,row in panel.items():
            out.update(verify_row(q,row,ranks[q]))
        report[tag]=dict(out)
        print(tag,out,flush=True)
    file=HERE/"audit.json"
    if verify:
        assert read(file)==report
    else:
        write(file,report)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
