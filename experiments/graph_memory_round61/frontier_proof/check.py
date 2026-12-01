"""Independent finite enumeration of exact ordered (ID, count) frontier certificates."""
import argparse
from collections import Counter
import hashlib
from itertools import permutations, product
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
N=4
ORDER=tuple(permutations(range(N)))


def ordered(scores, priority, candidates, k):
    chosen=sorted(candidates,key=lambda i:(-scores[i],priority[i]))[:k]
    return tuple((i,scores[i]) for i in chosen)


def packet(scores,k):
    pos=sorted((n for n in scores if n>0),reverse=True)
    threshold=pos[k-1] if len(pos)>=k else 1
    return {i for i,n in enumerate(scores) if n>=threshold}, threshold-1


def exhaustive():
    stats=Counter()
    for initial in product(range(4),repeat=N):
        for k in (1,2):
            kept,base=packet(initial,k)
            others=set(range(N))-kept
            for event1,event2 in product(range(1<<N),repeat=2):
                has=lambda mask,i: (mask>>i)&1
                plus=tuple(has(event1,i)+has(event2,i) for i in range(N))
                actual=tuple(v+a for v,a in zip(initial,plus))
                if base==0:
                    # Positive scores are all present initially. Insert new
                    # partners and use the local eligible-ID order for zeroes.
                    known=tuple(initial[i]+plus[i] if i in kept else plus[i] for i in range(N))
                    assert known==actual
                    stats["full_exact_states"]+=1
                else:
                    known={i:initial[i]+plus[i] for i in kept}
                    unknown={i:base+plus[i] for i in others}
                    bulk=base+sum(any(has(mask,i) for i in others) for mask in (event1,event2))
                    assert all(actual[i]<=upper<=bulk for i,upper in unknown.items())
                    theta=sorted(known.values(),reverse=True)[k-1]
                    worst=max(unknown.values(),default=-1)
                    scalar=not others or theta>bulk
                    strict=theta>worst
                    assert not scalar or strict
                    stats["scalar_certified_states"]+=int(scalar)
                    stats["per_id_certified_states"]+=int(strict)
                    stats["per_id_only_states"]+=int(strict and not scalar)
                    stats["bounded_states"]+=1
                for tie in ORDER:
                    answer=ordered(actual,tie,range(N),k)
                    if base==0:
                        assert answer==ordered(known,tie,range(N),k)
                    else:
                        tentative=ordered(known,tie,known,k)
                        cutoff=tentative[-1][0]
                        # Compare each unknown ID's best possible lexicographic
                        # ordering with the kth known pair.
                        lex=all((ub,-tie[i])<(theta,-tie[cutoff]) for i,ub in unknown.items())
                        if strict or lex:
                            assert tentative==answer
                        if lex and not strict:
                            stats["tie_aware_extra_rank_checks"]+=1
                        if theta==worst:
                            stats["equality_cases"]+=1
                            stats["false_naive_greater_equal"]+=int(tentative!=answer)
                    stats["gold_rankings_computed"]+=1
    return dict(stats)


def counterexamples():
    # k=1; ties favor the first item in 'ordering'. Lists contain (id,score).
    def show(start, end, ordering, retained, upper, relation, cause):
        pos={v:i for i,v in enumerate(ordering)}
        answer=lambda keys,values: list(ordered(values,pos,keys,1)[0])
        predicted=answer(retained,start)
        gold=answer(range(len(end)),end)
        assert predicted!=gold and (predicted[1]>=upper if relation==">=" else predicted[1]>upper)
        return dict(client_scores=start,source_scores=end,retained=retained,claimed_upper=upper,
                    condition=relation,tie_order=ordering,incorrect=predicted,correct=gold,cause=cause)
    return {
        "equality":show([2,0],[2,2],[1,0],[0],2,">=",
            "At admission source scores were (2,1). Observed +1 to ID 1 only raises its bound to 2."),
        "missed_known_decrease":show([2,0],[1,1],[1,0],[0],1,">",
            "Source initially (2,1). Removing one incidence of ID 0 is ignored by an append-only reader."),
        "missed_unknown_increase":show([2,0],[2,2],[1,0],[0],1,">",
            "Source initially (2,1); +1 to ID 1 was lost. Claimed upper 1 is stale."),
        "invalid_global_decrement":show([3,0,0],[3,1,3],[2,0,1],[0],2,">",
            "Source initially (3,2,2); +1 to ID 2 then -1 to ID 1. Subtracting one from the scalar maximum for every deletion reduces it below ID 2's true score.")}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    protocol=(HERE.parent/"frontier_cache/PROTOCOL.md").read_bytes().replace(b"\r\n",b"\n")
    output=dict(sha256_protocol_lf=hashlib.sha256(protocol).hexdigest(),
                domain=dict(partners=N,k=[1,2],initial_scores=[0,1,2,3],event_sequence_length=2,
                            event_alphabet="all 16 subsets; empty also models unrelated writes",
                            tie_orders=len(ORDER)),
                exhaustive=exhaustive(),counterexamples=counterexamples())
    f=HERE/"proof.json"
    if args.verify:
        assert json.loads(f.read_bytes())==output
    else:
        f.write_text(json.dumps(output,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(output["exhaustive"])


if __name__=="__main__":
    main()
