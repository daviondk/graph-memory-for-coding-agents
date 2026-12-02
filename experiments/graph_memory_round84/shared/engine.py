"""Persist client state solely as a byte string; decode ephemeral rows for each operation."""
ARMS=("InternWrite","RawWrite","RawFirstHit","InternFirstHit","RowRefWrite","Fixed4","LatestRaw","Fused","FullRawUnlimited")
FIRST={"InternFirstHit","RawFirstHit"}
INTERN={"InternWrite","InternFirstHit"}
RAW={"RawWrite","RawFirstHit"}
POOLED=INTERN|RAW|{"RowRefWrite"}


def require(test,reason):
    if not test:
        raise ValueError(reason)


def vb(x):
    require(x>=0,"unsigned integer")
    b=bytearray()
    while x>=128:
        b.append(128+(x&127))
        x>>=7
    b.append(x)
    return bytes(b)


def takevb(buf,p):
    out=shift=0
    while True:
        v=buf[p]
        p+=1
        out|=(v&127)<<shift
        if v<128:
            return out,p
        shift+=7


def packed(words):
    h="".join("%013x"%w for w in words)
    return bytes.fromhex(h+("0" if len(h)%2 else ""))


def takewords(buf,i,d):
    stop=i+(52*d+7)//8
    require(stop<=len(buf),"truncated words")
    h=buf[i:stop].hex()
    return tuple(int(h[j:j+13],16) for j in range(0,13*d,13)),stop


def flags(values,bits):
    out=bytearray((len(values)*bits+7)//8)
    for i,val in enumerate(values):
        out[bits*i//8]|=val<<(bits*i%8)
    return bytes(out)


def parse(policy,widths,blob):
    n=len(widths)
    if n==0:
        require(not blob,"empty initial state")
        return [],()
    if policy=="Fused":
        return [None]*n,()
    if policy=="LatestRaw":
        row=takewords(blob,0,widths[-1])[0] if blob or not widths[-1] else None
        return [None]*(n-1)+[row],()
    bits=2 if policy=="RowRefWrite" else 1
    pos=(n*bits+7)//8 if policy in POOLED else 0
    dictionary=()
    if policy in INTERN:
        count,pos=takevb(blob,pos)
        dictionary,pos=takewords(blob,pos,count)
    rows=[]
    for i,d in enumerate(widths):
        tag=(blob[bits*i//8]>>(bits*i%8))&((1<<bits)-1) if policy in POOLED else int(policy=="FullRawUnlimited" or d<=4)
        row=None
        if tag==2:
            jump,pos=takevb(blob,pos)
            require(jump>0 and jump<=i and rows[i-jump] is not None,"invalid reference")
            row=rows[i-jump]
        elif tag==1 and policy in INTERN:
            code=[]
            for _ in range(d):
                j,pos=takevb(blob,pos)
                code.append(dictionary[j])
            row=tuple(code)
        elif tag==1:
            row,pos=takewords(blob,pos,d)
        require(tag<3 and (row is None or len(row)==d),"directory tag/width")
        rows.append(row)
    require(pos==len(blob),"image consumed")
    return rows,dictionary


def encode_pooled(policy,rows,existing):
    stored=[int(row is not None) for row in rows]
    if policy in RAW:
        return flags(stored,1)+b"".join(packed(row) for row in rows if row is not None)
    if policy in INTERN:
        dictionary=list(existing)
        reverse={v:j for j,v in enumerate(dictionary)}
        code=bytearray()
        for row in rows:
            if row is None:
                continue
            for x in row:
                if x not in reverse:
                    reverse[x]=len(dictionary)
                    dictionary.append(x)
                code.extend(vb(reverse[x]))
        return flags(stored,1)+vb(len(dictionary))+packed(dictionary)+code
    require(policy=="RowRefWrite","unexpected encoding")
    literal={}
    code=bytearray()
    for i,row in enumerate(rows):
        if row is None:
            continue
        if row in literal:
            code.extend(vb(i-literal[row]))
            stored[i]=2
        else:
            code.extend(packed(row))
            literal[row]=i
    return flags(stored,2)+code


def write(policy,history,blob,words):
    n=len(history)+1
    require(all(type(x) is int and 0<=x<1<<52 for x in words) and len(set(words))==len(words),"source words")
    if policy in POOLED:
        rows,old=parse(policy,history,blob)
        if policy not in FIRST:
            candidate=encode_pooled(policy,rows+[tuple(words)],old)
            if len(candidate)<=26*n:
                return candidate,"accepted"
        nxt=encode_pooled(policy,rows+[None],old)
        require(len(nxt)<=26*n,"directory fits growing budget")
        return nxt,"deferred" if policy in FIRST else "rejected"
    raw=packed(words)
    if policy=="Fixed4":
        return (blob+raw,"accepted") if len(words)<=4 else (blob,"rejected")
    if policy=="LatestRaw":
        return (raw,"accepted") if len(raw)<=26*n else (b"","rejected")
    if policy=="FullRawUnlimited":
        return blob+raw,"accepted"
    require(policy=="Fused","unknown plan")
    return b"","deferred"


def local(policy,widths,blob,i,q):
    retained,_=parse(policy,widths,blob)
    row=retained[i]
    if row is None:
        return False,()
    return True,row if q in row else ()


def after(policy,widths,i,blob,remote):
    if policy not in FIRST or not remote:
        return blob,"unchanged"
    rows,old=parse(policy,widths,blob)
    require(rows[i] is None,"already resident")
    rows[i]=tuple(remote)
    candidate=encode_pooled(policy,rows,old)
    return (candidate,"accepted") if len(candidate)<=26*len(widths) else (blob,"rejected")

