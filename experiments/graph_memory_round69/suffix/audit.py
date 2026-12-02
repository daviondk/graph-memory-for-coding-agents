"""Verify the latest admissible start, including rollover, against literal weighted rank outcomes."""
import argparse
from collections import Counter
from itertools import product
from pathlib import Path
import random

from index import DeadlineIndex
from bank import read,save
import importlib.util
spec=importlib.util.spec_from_file_location("rational_reference", Path(__file__).resolve().parents[1]/"reachability/audit.py")
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
all_winners=module.all_winners

HERE=Path(__file__).resolve().parent


def run():
    rng=random.Random(69029)
    totals=Counter()
    for trial in range(140):
        h=rng.randint(1,6)
        k=rng.randrange(5)
        index=DeadlineIndex(h,k)
        full=[]
        for t in range(rng.randint(2*h+1,3*h+5)):
            members=tuple(rng.sample(range(1,8),rng.randrange(5)))
            event=(rng.randint(max(1,len(members)),12),members)
            full.append(event)
            index.add(event)
            totals["updates"]+=1
            totals["rotations"]+=t>=2*h and t%h==0
            assert index.size()["max_bitmap_bits"]<=2*h
            for length in range(1,min(h,t+1)+1):
                expected=all_winners(full[-length:],k)
                assert index.get(length)==expected
                totals["checked_suffixes"]+=1
                totals["enumerated_masks"]+=1<<length
    return dict(totals)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts=run()
    save(HERE/"audit.json",facts,args.verify)
    print(facts)
