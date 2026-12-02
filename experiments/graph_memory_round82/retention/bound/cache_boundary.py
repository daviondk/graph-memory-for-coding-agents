"""An exact archive-backed decision and exhaustive small-instance lower-bound checks."""
import argparse
import json
import sqlite3
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANCHORS = (0, 1, 2)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def positive(i):
    return 3 + 2*i + 1


def old_search(word, dimensions):
    return (*ANCHORS, *(3+2*i+((word>>i)&1) for i in range(dimensions)))


def ordered_top(events):
    values, last = {}, {}
    for step, paths in enumerate(events):
        for pos, path in enumerate(paths):
            values[path] = values.get(path,0) + Fraction(1,len(paths))
            last[path] = (step,-pos)
    return tuple(sorted(values,key=lambda x:(values[x],last[x]),reverse=True)[:3])


def output_for(bit, coordinate):
    return (0,1,positive(coordinate) if bit else 2)


def family_test(m):
    count=0
    for word in range(1<<m):
        old=old_search(word,m)
        require(ordered_top([old])==ordered_top([old,ANCHORS])==ordered_top([ANCHORS])==ANCHORS,
                "same visible past")
        for coordinate in range(m):
            update=(0,1,positive(coordinate))
            released=ordered_top([ANCHORS,update])
            complete=ordered_top([old,ANCHORS,update])
            bit=word>>coordinate & 1
            require(complete==output_for(bit,coordinate),"full answer")
            require(released==output_for(1,coordinate),"released-only answer")
            require((set(released)==set(complete))==bool(bit),"zero-cost protection iff bit is one")
            count+=1
    return count


def partitions(size):
    """Unlabelled nonempty cells of every deterministic cache encoder."""
    cells=[]
    def visit(word):
        if word==size:
            yield tuple(tuple(c) for c in cells)
            return
        for cell in cells:
            cell.append(word)
            yield from visit(word+1)
            cell.pop()
        cells.append([word])
        yield from visit(word+1)
        cells.pop()
    yield from visit(0)


def partition_test(weights):
    m=len(weights)
    optimum=[None]*(m+1)
    count=0
    for cells in partitions(1<<m):
        count+=1
        probes=0
        for cell in cells:
            for i,weight in enumerate(weights):
                possible={(word>>i)&1 for word in cell}
                if len(possible)>1:
                    probes+=len(cell)*weight
        for b in range(m+1):
            if len(cells)<=1<<b:
                optimum[b]=probes if optimum[b] is None else min(probes,optimum[b])
    expected=[(1<<m)*sum(sorted(weights,reverse=True)[b:]) for b in range(m+1)]
    require(count==4140 and optimum==expected,"all partitions vs theorem")
    return dict(partitions=count, minimum_fallback=optimum,weighted_queries=(1<<m)*sum(weights))


class Archive:
    """One observable archive call per unresolved decision; input table stores old edges only."""
    def __init__(self):
        self.db=sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE old_edges(path INTEGER PRIMARY KEY)")
        self.probes=0
        self.db.set_trace_callback(self.trace)

    def trace(self,statement):
        if statement.startswith("SELECT "):
            self.probes+=1

    def ingest(self,paths):
        self.db.execute("DELETE FROM old_edges")
        self.db.executemany("INSERT INTO old_edges VALUES (?)",[(p,) for p in paths])

    def member(self,path):
        return self.db.execute("SELECT 1 FROM old_edges WHERE path=?",(path,)).fetchone() is not None


def decide(cache,budget,coordinate,archive):
    # The retained coordinates [0,budget) are public and fixed independently of the payload.
    bit=(cache>>coordinate)&1 if coordinate<budget else int(archive.member(positive(coordinate)))
    return output_for(bit,coordinate),not bit


def sqlite_test(m=8):
    weights=list(range(m,0,-1))
    archive=Archive()
    results=[]
    try:
        for budget in range(m+1):
            fallback=weighted=0
            for word in range(1<<m):
                archive.ingest(old_search(word,m))
                cache=word & ((1<<budget)-1)
                for i,w in enumerate(weights):
                    before=archive.probes
                    answer, restore=decide(cache,budget,i,archive)
                    queries=archive.probes-before
                    bit=(word>>i)&1
                    require(answer==output_for(bit,i) and restore==(not bit),"actual SQLite decision")
                    require(queries==int(i>=budget),"SQL trace")
                    fallback+=queries
                    weighted+=w*queries
            require(weighted==(1<<m)*sum(weights[budget:]),"weighted optimum")
            results.append(dict(bits=budget,probes=fallback,weighted_probes=weighted))
        return dict(dimensions=m,weights=weights,queries_per_budget=m*(1<<m),
                    weighted_queries_per_budget=sum(weights)*(1<<m),total_sql_reads=archive.probes,results=results)
    finally:
        archive.db.close()


def demo(word,bits,coordinate):
    m=len(word)
    require(m>0 and set(word)<={"0","1"} and 0<=bits<=m and 0<=coordinate<m,"word / bits / coordinate")
    # String is written in display order: its leftmost bit has coordinate zero.
    payload=sum((c=="1")<<i for i,c in enumerate(word))
    archive=Archive()
    try:
        source=old_search(payload,m)
        archive.ingest(source)
        cache=payload&((1<<bits)-1)
        answer,restore=decide(cache,bits,coordinate,archive)
        print(json.dumps(dict(prefix_top=ANCHORS,available_bits=bits,coordinate=coordinate,
                              archive_decision_queries=archive.probes,exact_top=answer,
                              must_restore_old_source=restore,
                              literal_top=ordered_top([source,ANCHORS,(0,1,positive(coordinate))]))))
    finally:
        archive.db.close()


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--demo",metavar="BIT_STRING")
    cli.add_argument("--bits",type=int,default=2)
    cli.add_argument("--coordinate",type=int,default=3)
    args=cli.parse_args()
    if args.demo is not None:
        demo(args.demo,args.bits,args.coordinate)
    else:
        results=dict(ranked_queries={m:family_test(m) for m in range(1,9)},
                     exhaustive_uniform=partition_test([1,1,1]),exhaustive_skew=partition_test([4,2,1]),
                     sqlite=sqlite_test())
        path=HERE/"results.json"
        buf=(json.dumps(results,sort_keys=True,indent=2)+"\n").encode()
        if args.verify:
            require(path.read_bytes()==buf,"published results")
        else:
            path.write_bytes(buf)
        print(sum(results["ranked_queries"].values()),results["exhaustive_skew"],results["sqlite"])
