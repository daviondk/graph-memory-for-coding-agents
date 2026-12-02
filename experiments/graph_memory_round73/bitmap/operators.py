"""Materialize runner-up provenance by exact scalar traversal or bit-sliced execution."""
from select_bitmap import HERE
from panel import prepare, reference
from cohorts import compile_memory, top
from reach import Index


def masks(fixed, groups):
    active = [fixed]
    for g in groups:
        active += [v | g for v in active]
    return active


def collect(names, n, answers):
    buffers = {p: bytearray((n+7)//8) for p in names}
    for i, p in answers:
        if p is not None:
            buffers[p][i//8] |= 1 << (i % 8)
    return {p:int.from_bytes(b,"little") for p,b in buffers.items()}


def sort_or_cohort(es, fixed, groups, cohort):
    active = masks(fixed,groups)
    names = {p for _,row in es for p in row}
    if cohort:
        memory = compile_memory(es,2)
        rank = lambda m: top(memory,m)
    else:
        prepared = prepare(es)
        rank = lambda m: reference(prepared,m)
    def answers():
        for i,m in enumerate(active):
            order = rank(m)
            yield i, order[1] if len(order)>1 else None
    return collect(names,len(active),answers())


def gray(es,fixed,groups):
    idx=Index(es,fixed,groups)
    scores,bits,live=idx.state([0])
    # Preserve the exact comparison key and update it only for affected addresses.
    stride=max(idx.last)+1
    keys=[v*stride+idx.tags[p][bits[p].bit_length()] for p,v in enumerate(scores)]
    def answers():
        nonlocal live
        for i in range(1<<len(groups)):
            if i:
                j=(i & -i).bit_length()
                sign=-1 if live & idx.groups[j] else 1
                live ^= idx.groups[j]
                for p,delta,bit in idx.changes[j]:
                    scores[p] += sign*delta
                    bits[p] ^= bit
                    keys[p] = scores[p]*stride+idx.tags[p][bits[p].bit_length()]
            best=second=0
            first=runner=None
            for p,k in enumerate(keys):
                if k>best:
                    best,second=k,best
                    first,runner=p,first
                elif k>second:
                    second,runner=k,p
            yield i ^ (i>>1), None if runner is None else idx.names[runner]
    return collect(idx.names,1<<len(groups),answers())


def greater(left,right):
    carry=0
    for a,b in zip(left,right):
        carry=(a & ~b) | (carry & ~(a^b))
    return carry


def slices(index,g):
    worlds=1<<g
    all_worlds=(1<<worlds)-1
    active=[all_worlds]
    for j in range(g):
        block=1<<j
        active.append((all_worlds//((1<<block)+1))<<block)
    score_bits=max(sum(c) for c in zip(*index.score)).bit_length()
    tag_bits=max(index.last).bit_length()
    for p in range(len(index.names)):
        scores=[0]*score_bits
        tags=[0]*tag_bits
        seen=0
        for j in sorted(index.all_groups,key=lambda j:index.tag[j][p],reverse=True):
            tag=index.tag[j][p]
            if not tag:
                break
            value=index.score[j][p]
            selector=active[j]
            # Add the scalar contribution simultaneously to the selected worlds.
            carry=0
            for i in range(score_bits):
                extra=selector if value & (1<<i) else 0
                a=scores[i]
                scores[i]=a ^ extra ^ carry
                carry=(a & extra) | ((a ^ extra) & carry)
            latest=selector & ~seen
            for i in range(tag_bits):
                if tag & (1<<i):
                    tags[i] |= latest
            seen |= selector
        yield tags+scores,seen


def bitmap(es,fixed,groups):
    idx=Index(es,fixed,groups)
    rows=list(slices(idx,len(groups)))
    best=[0]*len(rows[0][0])
    second=best.copy()
    for row,_ in rows:
        swap=greater(row,best)
        lower=[]
        for i,(high,new) in enumerate(zip(best,row)):
            delta=(high^new) & swap
            best[i]=high^delta
            lower.append(new^delta)
        update=greater(lower,second)
        second=[v ^ ((v^other) & update) for v,other in zip(second,lower)]
    maps={}
    for name,(key,present) in zip(idx.names,rows):
        different=0
        for a,b in zip(key,second):
            different |= a^b
        maps[name]=present & ~different
    return maps


METHODS={"sort":lambda e,f,g:sort_or_cohort(e,f,g,False),"gray":gray,
         "cohort":lambda e,f,g:sort_or_cohort(e,f,g,True),"bit_slices":bitmap}
