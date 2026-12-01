"""Portable offline navigation replay. Needs only the adjacent cases.json.gz and Python standard library."""
import argparse
import gzip
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
NAMES=("Recency + path","Protect first","Protect all visited","Matched placebo")


def render_orders(case):
    base=case["base"]
    visited=case["visited"]
    assert visited==base[:len(visited)] and len(base)==len(set(base))
    def after(slots,picks):
        prefix=base[:slots]
        assert not set(prefix)&set(picks)
        return prefix+picks+[v for v in base[slots:] if v not in picks]
    s=max(1,len(visited))
    return (base,after(1,case["real"]),after(s,case["real"]),after(s,case["placebo"]))


def check(case):
    orders=render_orders(case)
    y=case["target"]
    for order,rank in zip(orders,case["expected"],strict=True):
        assert len(order)==len(case["base"]) and set(order)==set(case["base"])
        assert (order.index(y)+1 if y in order else 0)==rank
    m=len(case["visited"])
    assert orders[2][:m]==orders[0][:m]==orders[3][:m]
    return orders


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case",default="gain-1",choices=("gain-1","gain-2","loss","protected-repeat"))
    parser.add_argument("--k",type=int,default=3,choices=(1,3,5))
    parser.add_argument("--reveal",action="store_true",help="show the file actually read next and its rank")
    parser.add_argument("--verify",action="store_true",help="check all full candidate permutations and expected target ranks")
    args=parser.parse_args()
    cases=json.loads(gzip.decompress((HERE/"cases.json.gz").read_bytes()))
    if args.verify:
        for name,case in cases.items():
            check(case)
            print("PASS",name,"candidates",len(case["base"]), "previously visited",len(case["visited"]))
        return
    case=cases[args.case]
    ranked=check(case)
    fmt=lambda seq:", ".join("F"+str(v) for v in seq) or "(none)"
    print(f"Case {args.case} | {len(case['base'])} candidates | top {args.k}")
    print("Previously read alternatives, newest first:",fmt(case["visited"]))
    print("From the visible imports:",fmt(case["real"]))
    print("Matched comparison files:",fmt(case["placebo"]))
    for label,order in zip(NAMES,ranked,strict=True):
        print(f"{label:19}  {fmt(order[:args.k])}")
    if args.reveal:
        print("Observed next distinct Read: F"+str(case["target"]),"(new)" if case["novel"] else "(revisit)")
        print("Full-list positions:",", ".join(f"{n} = {r or 'absent'}" for n,r in zip(NAMES,case["expected"])))
    else:
        print("Add --reveal to inspect the observed next Read.")


if __name__=="__main__":
    main()
