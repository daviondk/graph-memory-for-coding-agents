"""Four self-contained storage layouts for the frozen chronological file ranker."""
from collections import defaultdict
from pathlib import Path
import sys
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"factorial"))
from ablate import State


def unsigned(value):
    if value < 0:
        raise ValueError("negative unsigned field")
    buf=bytearray()
    while value >= 128:
        buf.append((value & 127)|128)
        value >>= 7
    buf.append(value)
    return bytes(buf)


def pack_dictionary(words):
    buf=bytearray(unsigned(len(words)))
    reservoir=bits=0
    for word in words:
        assert 0<=word<2**52
        reservoir |= word << bits
        bits+=52
        while bits>=8:
            buf.append(reservoir&255)
            bits-=8
            reservoir>>=8
    if bits:
        buf.append(reservoir)
    assert len(buf)==len(unsigned(len(words)))+(len(words)*52+7)//8
    return bytes(buf)


class Reader:
    def __init__(self,data):
        self.body=data
        self.i=0

    def integer(self):
        num=bits=0
        while True:
            x=self.body[self.i]
            self.i+=1
            num|=(x&127)<<bits
            if x<128:
                return num
            bits+=7

    def dictionary(self):
        n=self.integer()
        end=self.i+(n*52+7)//8
        mask=(1<<52)-1
        reservoir=bits=0
        out=[]
        for _ in range(n):
            while bits<52:
                reservoir |= self.body[self.i]<<bits
                self.i+=1
                bits+=8
            out.append(reservoir&mask)
            reservoir>>=52
            bits-=52
        if self.i!=end or reservoir:
            raise ValueError("invalid dictionary padding")
        return out


class Journal:
    def __init__(self):
        self.batches=[]
        self.pending=[]

    def confirm(self,start,f):
        self.pending.append((start,f))

    def write(self,row):
        self.batches.append((self.pending,tuple(row)))
        self.pending=[]


def journal_payload(first,log,reference,index):
    put=bytearray(unsigned(first)+unsigned(len(log.batches)))
    prev_start=0
    by_row={}
    assert not log.pending
    for i,(receipts,row) in enumerate(log.batches):
        put.extend(unsigned(len(receipts)))
        for start,f in receipts:
            diff=start-prev_start
            put.extend(unsigned(2*diff if diff>=0 else -2*diff-1))
            put.extend(unsigned(index[f]))
            prev_start=start
        if reference:
            literal=unsigned(2*len(row))+b"".join(unsigned(index[f]) for f in row)
            if row in by_row:
                ref=unsigned(2*(i-by_row[row])+1)
                if len(ref)<len(literal):
                    literal=ref
            by_row[row]=i
        else:
            literal=unsigned(len(row))+b"".join(unsigned(index[f]) for f in row)
        put.extend(literal)
    return bytes(put)


def state_payload(first,s,grouped,index):
    put=bytearray(unsigned(first)+unsigned(s.searches))
    def add(*nums):
        for v in nums:
            put.extend(unsigned(v))
    if grouped:
        groups=defaultdict(list)
        for f,(last,pos,width,best,count) in s.files.items():
            groups[last].append((pos,f,width,best,count))
        add(len(groups))
        previous=0
        for last,items in sorted(groups.items()):
            ordered=sorted(items)
            add(last-previous,ordered[0][2],len(ordered))
            previous=last
            previous_pos=0
            for pos,f,width,best,count in ordered:
                add(index[f],pos-previous_pos-1,pos-best,count-1)
                previous_pos=pos
    else:
        add(len(s.files))
        prev=-1
        for f in sorted(s.files):
            last,pos,width,best,count=s.files[f]
            k=index[f]
            add(k-prev-1,s.searches-last,pos,width,best,count)
            prev=k
    add(len(s.reads))
    prev=-1
    for f in sorted(s.reads):
        k=index[f]
        count,start=s.reads[f]
        add(k-prev-1,count-1,start)
        prev=k
    return bytes(put)


def images(first,s,j):
    words=sorted(s.files.keys()|s.reads.keys())
    mapping={w:i for i,w in enumerate(words)}
    dictionary=pack_dictionary(words)
    blobs=[]
    for fmt in range(4):
        payload=(journal_payload(first,j,fmt==1,mapping) if fmt<2
                 else state_payload(first,s,fmt==3,mapping))
        body=dictionary+payload
        for comp,data in enumerate((body,zlib.compress(body,9))):
            blobs.append(bytes([2*fmt+comp])+data)
    return blobs,len(dictionary)


def restore(blob, keep_log=True):
    format_id,compressed=divmod(blob[0],2)
    if format_id not in range(4):
        raise ValueError("no such format")
    source=Reader(zlib.decompress(blob[1:]) if compressed else blob[1:])
    words=source.dictionary()
    get=source.integer
    first=get()
    count=get()
    s=State()
    if format_id<2:
        log=Journal() if keep_log else None
        history=[] if format_id==1 else None
        previous=0
        for i in range(count):
            for _ in range(get()):
                diff=get()
                previous+= diff//2 if diff%2==0 else -(diff//2)-1
                f=words[get()]
                s.confirm(previous,f)
                if log is not None:
                    log.confirm(previous,f)
            tag=get()
            if format_id and tag%2:
                distance=tag//2
                if not 0<distance<=i:
                    raise ValueError("invalid source reference")
                row=history[i-distance]
            else:
                n=tag//2 if format_id else tag
                row=tuple(words[get()] for _ in range(n))
            s.write(row)
            if history is not None:
                history.append(row)
            if log is not None:
                log.write(row)
    else:
        log=None
        s.searches=count
        if format_id==2:
            index=-1
            for _ in range(get()):
                index+=1+get()
                f=words[index]
                last=count-get()
                s.files[f]=(last,get(),get(),get(),get())
        else:
            last=0
            for _ in range(get()):
                last+=get()
                width=get()
                pos=0
                for _ in range(get()):
                    f=words[get()]
                    pos+=get()+1
                    s.files[f]=(last,pos,width,pos-get(),get()+1)
        index=-1
        for _ in range(get()):
            index+=1+get()
            s.reads[words[index]]=(get()+1,get())
    if source.i != len(source.body):
        raise ValueError("payload length mismatch")
    return first,s,log
