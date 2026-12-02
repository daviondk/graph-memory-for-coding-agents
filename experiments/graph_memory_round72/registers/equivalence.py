"""Exhaustive small transition system for the first-three equivalence inside the bounded family."""
from itertools import permutations
import sys
from roster import HERE,save
from forecast import update,limited

def check(verify):
    alphabet=(1,2,3,4)
    events=[(x,None) for length in range(1,5) for x in permutations(alphabet,length)]
    events.extend(((),(op,p)) for op in ("read","edit") for p in alphabet)
    events.append(((),None))
    zero=((),(),(),0)
    # 4 equals the full alphabet. Explore distinct states at each depth, including repeated searches.
    frontier={(zero,zero)};total=queries=0;counts=[]
    for depth in range(4):
        counts.append(len(frontier))
        for a,b in frontier:
            for i in range(3):assert a[i]==b[i][:3]
            assert a[3]==min(3,b[3])
            for typ,u in (("read",False),("edit",False),("read",True)):
                assert limited(a,typ,u)[0]==limited(b,typ,u)[0]
                queries+=1
        if depth<3:
            newer=set()
            for a,b in frontier:
                for x,y in events:
                    newer.add((update(a,x,y,3),update(b,x,y,4)));total+=1
            frontier=newer
    a=update(zero,(1,2,3),None,2);b=update(zero,(1,2,3),None,3)
    assert limited(a,"read")[0]==[1,2] and limited(b,"read")[0]==[1,2,3]
    out=dict(depth=3,events=len(events),states_by_depth=counts,transition_checks=total,request_checks=queries,k2_counterexample=[[1,2],[1,2,3]])
    save(HERE/"equivalence.json",out,verify);print(out)

if __name__=="__main__":check("--verify" in sys.argv)
