"""Independent exact arithmetic; separately replay all physical DBs and group policies."""
from fractions import Fraction
from itertools import product
from collections import Counter
import random

from engine import PLANS, load_rows, ordering, audit_bounds, selected


def orders(source,bounds):
    values={}
    for flags in product((False,True),repeat=len(bounds)-1):
        chosen=(*flags,True)
        mask=sum(1<<g for g,v in enumerate(chosen) if v)
        vote=Counter()
        last={}
        for g,(lo,hi) in enumerate(bounds):
            if chosen[g]:
                for j in range(lo,hi):
                    files=source[j][1]
                    for pos,f in enumerate(files):
                        vote[f]+=Fraction(1,len(files))
                        last[f]=(-j,pos)
        values[mask]=tuple(sorted(vote,key=lambda f:(-vote[f],last[f])))
    union={f for order in values.values() for f in order}
    extrema={}
    for file in union:
        places=[(order.index(file)+1,mask) for mask,order in values.items() if file in order]
        lo=min(p for p,m in places)
        hi=max(p for p,m in places)
        extrema[file]=[lo,hi,len(places)<len(values),min(m for p,m in places if p==lo),min(m for p,m in places if p==hi)]
    return values,extrema


def synthetic():
    # Changed denominators/recency, same-event position ties, and absent optional items.
    import math
    cases=[([[0,1],[1,2],[0,2]],[(0,1),(1,3)]),
           ([[9,8],[6],[8,9]],[(0,2),(2,3)]),
           ([[1],[2,3,4],[4,2],[5,6]],[(0,1),(1,3),(3,4)])]
    rng=random.Random(71073)
    for _ in range(120):
        n=rng.randrange(1,8)
        files=[rng.sample(range(9),rng.randrange(1,6)) for _ in range(n)]
        cuts=[0]+[k for k in range(1,n) if rng.getrandbits(1)]+[n]
        cases.append((files,list(zip(cuts,cuts[1:]))))
    checks=0
    for files,bounds in cases:
        unit=math.lcm(*map(len,files))
        atoms=[[(p,unit//len(files[j]),j*65536-i) for j in range(lo,hi) for i,p in enumerate(files[j])] for lo,hi in bounds]
        assert ordering(atoms,0)==()
        expected,limits=orders(list(enumerate(files)),bounds)
        assert all(ordering(atoms,m)==r for m,r in expected.items()) and audit_bounds(atoms)==limits
        checks+=len(expected)
    return dict(cases=len(cases),orders=checks)


def run(dbs, windows, frozen, tables):
    checks=Counter()
    for db in dbs.values():
        for name,expected in tables.items():
            raw=[tuple(row) for row in db.execute("SELECT * FROM "+name)]
            assert set(raw)==set(expected) and len(raw)==len(expected)
    for wid,(panel,sid,stop,source,bounds) in windows.items():
        expected,limits=orders(source,bounds)
        saved=frozen[panel,sid,stop]
        assert len(expected)==saved["counts"]["group_worlds"]
        assert [sum(1<<j for j in range(a,b)) for a,b in bounds]==saved["groups"]
        assert sum(v[0]<=3 for v in limits.values())==saved["counts"]["possible"]
        assert sum(v[1]<=3 and not v[2] for v in limits.values())==saved["counts"]["guaranteed"]
        checks["windows"]+=1
        checks["reference_orders"]+=len(expected)
        checks["file_bounds"]+=len(limits)
        for plan in PLANS:
            db=dbs[plan if plan in dbs else "raw"]
            groups=load_rows(db,plan,wid)
            assert all(ordering(groups,m)==o for m,o in expected.items())
            assert audit_bounds(groups)==limits
            checks["physical_orders"]+=len(expected)
    return dict(real=dict(checks),synthetic=synthetic(),source_roundtrip_all_three=True)
