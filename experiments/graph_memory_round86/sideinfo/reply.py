"""Lossless result frames conditioned on a known file and recoverable omitted rows."""
from collections import Counter
import zlib


class BitWriter:
    def __init__(self):
        self.payload=bytearray()
        self.pending=0
        self.nbits=0

    def put(self,value,width):
        assert 0<=value<1<<width
        self.pending|=value<<self.nbits
        self.nbits+=width
        while self.nbits>=8:
            self.payload.append(self.pending & 255)
            self.pending>>=8
            self.nbits-=8

    def finish(self):
        return bytes(self.payload)+(bytes([self.pending]) if self.nbits else b"")


class BitReader:
    def __init__(self,data):
        self.data=data
        self.offset=0

    def take(self,width):
        start=self.offset//8
        self.offset+=width
        stop=(self.offset+7)//8
        assert stop<=len(self.data)
        bits=int.from_bytes(self.data[start:stop],"little") >> ((self.offset-width)%8)
        return bits & ((1<<width)-1)

    def finish(self):
        assert (self.offset+7)//8==len(self.data)
        if self.offset%8:
            assert self.data[-1] >> (self.offset%8)==0


def vocabulary(anchors,file):
    return dict.fromkeys(w for k,row in sorted(anchors.items()) for w in row if w!=file)


def compress(raw):
    obj=zlib.compressobj(9,zlib.DEFLATED,-15)
    return obj.compress(raw)+obj.flush()


def image(rows,file,anchors,mode):
    if not rows:
        return bytes(4)
    header=len(rows).to_bytes(4,"big")+bytes([mode])+b"".join(k.to_bytes(8,"big") for k,row in rows)
    dictionary={w:i for i,w in enumerate(vocabulary(anchors if mode==4 else {},file))}
    out=BitWriter()
    for _,row in rows:
        assert row.count(file)==1
        if mode!=0:
            out.put(row.index(file),(len(row)-1).bit_length())
        for w in row:
            if mode and w==file:
                continue
            if mode in (2,4):
                match=w in dictionary
                out.put(int(match),1)
                if match:
                    out.put(dictionary[w],(len(dictionary)-1).bit_length())
                    continue
                dictionary[w]=len(dictionary)
            out.put(w,52)
    payload=out.finish()
    return header+(compress(payload) if mode==3 else payload)


def decode(packet,widths,file,local):
    n=int.from_bytes(packet[:4],"big")
    assert len(packet)>=4
    if n==0:
        assert len(packet)==4
        return []
    mode=packet[4]
    assert mode in range(5) and len(packet)>=5+8*n
    keys=[int.from_bytes(packet[5+8*i:13+8*i],"big") for i in range(n)]
    assert keys==sorted(set(keys))
    raw=packet[5+8*n:]
    stream=BitReader(zlib.decompress(raw,-15) if mode==3 else raw)
    words=list(vocabulary(local if mode==4 else {},file))
    observed=set(words)
    answer=[]
    for k in keys:
        d=widths[k]
        pos=stream.take((d-1).bit_length()) if mode else None
        assert pos is None or pos<d
        row=[]
        for i in range(d):
            if i==pos:
                row.append(file)
                continue
            if mode in (2,4) and stream.take(1):
                w=words[stream.take((len(words)-1).bit_length())]
            else:
                w=stream.take(52)
                if mode in (2,4):
                    assert w!=file and w not in observed
                    words.append(w)
                    observed.add(w)
            row.append(w)
        assert row.count(file)==1 and len(set(row))==d
        answer.append((k,tuple(row)))
    stream.finish()
    return answer


def property_cases():
    import random
    rnd=random.Random(860710)
    n=0
    for _ in range(280):
        u=rnd.choice([1,2,4,7,8,15,16,31,32,63,64,127,128,255,256])
        pool=[0,2**52-1]+rnd.sample(range(1,2**52-1),max(0,u-2)) if u>=2 else [0]
        file=rnd.choice(pool)
        rows=[]
        for k in range(rnd.randrange(1,16)):
            width=rnd.randint(1,min(20,u))
            line=rnd.sample([w for w in pool if w!=file],width-1)
            line.insert(rnd.randrange(width),file)
            rows.append((k,tuple(line)))
        hidden={k for k,_ in rows if rnd.randrange(2)}
        keep=[(k,w) for k,w in rows if k not in hidden]
        anchors={k:w for k,w in rows if k in hidden}
        widths=[len(w) for k,w in rows]
        for mode in range(5):
            packet=image(keep,file,anchors,mode)
            assert decode(packet,widths,file,anchors)==keep
            n+=1
    return n
