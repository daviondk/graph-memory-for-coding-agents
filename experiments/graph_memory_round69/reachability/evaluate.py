"""Replay all registered real windows, compare masks, and exercise a forward-updated winner set."""
import argparse
from collections import Counter
import random

from bank import HERE,read,save
from reach import PrefixIntersection,canonical,closure,enumeration,heads,latest,postings,project,rank,supported_masks


def trial(events,k,rng):
    win=closure(events,k)
    assert win==postings(events,k)==canonical(events,k)
    n=len(events)
    if n<=10:
        masks=range(1<<n)
    else:
        full=(1<<n)-1
        masks=sorted({0,full,*[full^(1<<j) for j in range(n)],*[m for _,m in supported_masks(events)],
                      *[rng.randrange(full+1) for _ in range(32)]})
    short=project(events,win)
    touched=set()
    for m in masks:
        original=rank(events,m,k)
        assert original==rank(short,m,k)
        touched.update(original)
    assert touched==win
    raw={p for _,ps in events for p in ps}
    h,l=heads(events,k),latest(events,k)
    assert h.issubset(win) and l.issubset(win)
    return dict(queries=len(masks),windows=1,events=n,all_files=len(raw),winner_files=len(win),
                full_links=sum(len(ps) for _,ps in events),winner_links=sum(len(ps) for _,ps in short),
                head_missing=len(win-h),latest_missing=len(win-l),inexact_head=int(h!=win),inexact_latest=int(l!=win),
                exhaustive=int(n<=10))


def panel(bank):
    reports={}
    rng=random.Random(69013)
    for window in (3,8,16):
        for k in (1,3,5):
            totals=Counter()
            for sequence in bank.values():
                active=[]
                state=PrefixIntersection(k)
                for ident,den,paths in sequence:
                    event=(den,tuple(paths))
                    if len(active)==window:
                        active.pop(0)
                        state=PrefixIntersection(k)
                        for _,ps in active:
                            state.add(ps)
                        totals["expiries"]+=1
                    state.add(event[1])
                    active.append(event)
                    assert state.winners==closure(active,k)
                    totals.update(trial(active,k,rng))
            reports[f"w{window}-k{k}"]=dict(totals)
    return reports


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--extra",help="Additional projected episode bank next to this script")
    args=cli.parse_args()
    inputs={s:read(HERE/(s+".json.gz")) for s in ("swe","mimo")}
    if args.extra:
        inputs[args.extra]=read(HERE/(args.extra+".json.gz"))
    facts={name:panel(bank) for name,bank in inputs.items()}
    save(HERE/("results.json" if not args.extra else args.extra+"-results.json"),facts,args.verify)
    for name,p in facts.items():
        print(name,p["w16-k3"])
