"""An exact positive-event representation of a file's last eight incident updates."""
from pathlib import Path
import sys

R62=Path(__file__).resolve().parents[2]/"graph_memory_round62"
sys.path.insert(0,str(R62/"retention_cost"))
from run import encode, decode


def advance(mask, references, step, positive):
    if mask & 128:
        references=references[1:]
    if positive:
        references=[*references,step]
    mask=((mask<<1)&255)|int(positive)
    assert mask.bit_count()==len(references)
    return mask,references


def enumerate_states():
    # Slots and event IDs have deliberately different coordinates and gaps.
    from itertools import combinations
    checked=0
    witnesses=0
    for initial in range(256):
        slots=[(j+1)*137 if initial&(1<<(7-j)) else None for j in range(8)]
        ids=[j for j in slots if j is not None]
        assert decode(encode(ids))==ids
        for seq in range(256):
            queue=slots.copy()
            state,refs=initial,ids.copy()
            for k in range(8):
                multi=bool(seq&(1<<k))
                new=10000+k
                queue=queue[1:]+[new if multi else None]
                state,refs=advance(state,refs,new,multi)
                assert refs==[j for j in queue if j is not None]
                assert state==sum((x is not None)<<(7-i) for i,x in enumerate(queue))
                checked+=1
    # When the IDs and their order are held fixed, differing ages can be observed
    # by adding singletons and asking which unique partners still have score one.
    for left,right in combinations(range(256),2):
        if left.bit_count()!=right.bit_count():
            continue
        def remaining(mask,k):
            return ((mask<<k)&255).bit_count()
        assert any(remaining(left,k)!=remaining(right,k) for k in range(1,9))
        witnesses+=1
    return dict(transitions=checked,distinguished_equal_cardinality_pairs=witnesses,
                single_file_counterexample=dict(initial_partner="x",singleton_steps=8,
                                                incident_score=0,skip_singletons_score=1))


if __name__=="__main__":
    import argparse,json
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    evidence=(json.dumps(enumerate_states(),indent=2,sort_keys=True)+"\n").encode()
    file=Path(__file__).with_name("finite.json")
    if args.verify:
        assert file.read_bytes()==evidence
    else:
        file.write_bytes(evidence)
    print(evidence.decode())
