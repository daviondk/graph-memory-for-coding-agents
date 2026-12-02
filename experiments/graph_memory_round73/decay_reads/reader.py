"""Exact top results over a newest-first row reader. Widths are encoded at store construction."""
from collections import Counter
from fractions import Fraction
from math import lcm

CONTRACTS=("ordered1","ordered3","set3")
STRATEGIES=("full","singleton","universal","width")
def varint(value):
    out=[]
    while value>=128:
        out.append(128+(value&127));value>>=7
    return bytes(out+[value])

class Messages:
    def __init__(self,chronological):
        self.rows=tuple(reversed(chronological))
        assert all(r and len(r)==len(set(r)) for r in self.rows)
        self.widths=tuple(varint(len(r)) for r in self.rows)
    def cursor(self):
        return Cursor(self.rows,self.widths)

class Cursor:
    def __init__(self,rows,widths):
        self._rows=rows;self._widths=widths;self.h=len(rows)
        self.rows_read=0;self.files_read=0;self.headers=0;self.header_bytes=0
        self.cache={}
    def next_row(self):
        row=self._rows[self.rows_read]
        self.rows_read+=1;self.files_read+=len(row)
        return row
    def width(self,age):
        assert self.rows_read<=age<self.h
        if age not in self.cache:
            packed=self._widths[age]
            self.headers+=1;self.header_bytes+=len(packed)
            self.cache[age]=sum((b&127)<<(7*j) for j,b in enumerate(packed))
        return self.cache[age]

def oracle(history):
    if not history:return []
    unit=lcm(*(len(r) for r in history))
    first=Counter();second=Counter();tie={}
    for i,rec in enumerate(history):
        for j,fp in enumerate(rec):
            first[fp]+=(unit//len(rec))*(1<<i)
            second[fp]+=unit//len(rec)
            tie[fp]=(-i,j)
    return sorted(first,key=lambda f:(-first[f],-second[f],tie[f],f))

def query(cursor,contract,plan):
    k=1 if contract=="ordered1" else 3
    as_set=contract=="set3"
    sums=Counter();seen=[];tie_scan=0;tie_files=0
    def done(names):
        out=sorted(names[:k]) if as_set else list(names[:k])
        return out,(cursor.rows_read,cursor.files_read,cursor.headers,cursor.header_bytes,tie_scan,tie_files)
    while cursor.rows_read<cursor.h:
        row=cursor.next_row();age=len(seen);seen.append(row)
        step=Fraction(1,(1<<age)*len(row))
        for f in row:sums[f]+=step
        if cursor.rows_read==cursor.h:break
        if plan=="full":continue
        if plan=="singleton":
            if k==1 and age==0 and len(row)==1:return done(row)
            continue
        if len(sums)<k:continue
        order=sorted(sums,key=sums.get,reverse=True)
        outside=sums[order[k]] if len(order)>k else 0
        gaps=[sums[order[k-1]]-outside]
        if not as_set:gaps.extend(sums[order[i]]-sums[order[i+1]] for i in range(k-1))
        slack=min(gaps)
        if slack<=0:continue
        # The geometric series for r..h-1 is (2**(h-r)-1) / 2**(h-1).
        r=cursor.rows_read
        bound=Fraction((1<<(cursor.h-r))-1,1<<(cursor.h-1))
        if slack>bound:return done(order)
        if plan=="width":
            bound=sum(Fraction(1,(1<<j)*cursor.width(j)) for j in range(r,cursor.h))
            if slack>bound:return done(order)
    final=sorted(sums,key=sums.get,reverse=True)
    boundary= len(final)>k and sums[final[k-1]]==sums[final[k]]
    inner=not as_set and any(sums[final[i-1]]==sums[final[i]] for i in range(1,min(k,len(final))))
    if inner or boundary:
        unweighted=Counter()
        tie_scan=1
        for row in seen:
            step=Fraction(1,len(row))
            for f in row:unweighted[f]+=step
            tie_files+=len(row)
        # Input insertion order of sums is newest source then its original position.
        final=sorted(sums,key=lambda f:(sums[f],unweighted[f]),reverse=True)
    return done(final)
