"""Standards-based DEFLATE streams and a fully paid word-level relative-row control."""
from pathlib import Path
import sys
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import reply

FIRST = 5
N_LAYOUTS = 4
N_DICTIONARIES = 3
RELATIVE = FIRST + N_LAYOUTS*N_DICTIONARIES


def header(rows, mode):
    return len(rows).to_bytes(4,"big") + bytes([mode]) + b"".join(k.to_bytes(8,"big") for k,r in rows)


def compact_words(words):
    return b"".join(w.to_bytes(7,"little") for w in words)


def layout(rows,q,kind):
    if kind == 0:
        return compact_words(w for _,row in rows for w in row)
    if kind == 3:
        return bytes(row.index(q) for _,row in rows) + compact_words(w for _,row in rows for w in row if w != q)
    out = reply.BitWriter()
    for _,row in rows:
        if kind == 2:
            out.put(row.index(q),(len(row)-1).bit_length())
        for w in row:
            if kind == 1 or w != q:
                out.put(w,52)
    return out.finish()


def undo_layout(raw,keys,widths,q,kind):
    out=[]
    if kind in (0,3):
        at = len(keys) if kind == 3 else 0
        for i,k in enumerate(keys):
            d = widths[k]
            pos = raw[i] if kind == 3 else None
            if pos is not None:
                assert pos < d
            row=[]
            for j in range(d):
                if j == pos:
                    row.append(q)
                else:
                    assert at+7 <= len(raw)
                    row.append(int.from_bytes(raw[at:at+7],"little"))
                    at += 7
            out.append((k,tuple(row)))
        assert at == len(raw)
    else:
        bits = reply.BitReader(raw)
        for k in keys:
            d=widths[k]
            pos = bits.take((d-1).bit_length()) if kind == 2 else None
            assert pos is None or pos<d
            out.append((k,tuple(q if j==pos else bits.take(52) for j in range(d))))
        bits.finish()
    return out


def dictionary(anchors,q,kind,variant):
    if variant == 0:
        return b""
    if variant == 1:
        return layout(sorted(anchors.items()),q,kind)[-32768:]
    return compact_words(reply.vocabulary(anchors,q))[-32768:]


def deflate(raw,dct):
    kw = {"zdict": dct} if dct else {}
    shortest=None
    for level in (1,6,9):
        for strategy in (zlib.Z_DEFAULT_STRATEGY,zlib.Z_FIXED):
            obj=zlib.compressobj(level,zlib.DEFLATED,-15,8,strategy,**kw)
            data=obj.compress(raw)+obj.flush()
            if shortest is None or len(data)<len(shortest):
                shortest=data
    return shortest


def inflate(data,dct):
    obj=zlib.decompressobj(-15,**({"zdict": dct} if dct else {}))
    raw=obj.decompress(data)+obj.flush()
    assert obj.eof and not obj.unused_data and not obj.unconsumed_tail
    return raw


def nonquery(row,q):
    return tuple(w for w in row if w!=q)


def encode_relative(rows,q,anchors):
    refs=[nonquery(row,q) for k,row in sorted(anchors.items())]
    bits=reply.BitWriter()
    for _,words in rows:
        t=nonquery(words,q)
        bits.put(words.index(q),(len(words)-1).bit_length())
        idx_width=len(refs).bit_length()
        options=[[(0,idx_width),*((w,52) for w in t)]]
        for j,r in enumerate(refs,1):
            select=[(j,idx_width)]
            if r==t:
                options.append(select+[(0,2)])
            if len(t)==len(r):
                replace=select+[(1,2)]
                for i,w in enumerate(t):
                    same=(w==r[i])
                    replace.append((int(same),1))
                    if not same:
                        replace.append((w,52))
                options.append(replace)
            matches=select+[(2,2)]
            positions={v:i for i,v in enumerate(r)}
            for w in t:
                matches.append((int(w in positions),1))
                matches.append((positions[w],(len(r)-1).bit_length()) if w in positions else (w,52))
            options.append(matches)
            shared=min(len(r),len(t))
            pre=suffix=0
            while pre<shared and r[pre]==t[pre]:
                pre+=1
            while suffix<shared-pre and r[-1-suffix]==t[-1-suffix]:
                suffix+=1
            mid=t[pre:len(t)-suffix]
            options.append(select+[(3,2),(pre,shared.bit_length()),(suffix,(shared-pre).bit_length()),
                                   *((w,52) for w in mid)])
        choice=min(options,key=lambda fields:sum(width for _,width in fields))
        for value,width in choice:
            bits.put(value,width)
        refs.append(t)
    return bits.finish()


def undo_relative(raw,keys,widths,q,anchors):
    refs=[nonquery(row,q) for k,row in sorted(anchors.items())]
    bits=reply.BitReader(raw)
    answer=[]
    for k in keys:
        d=widths[k]
        pos=bits.take((d-1).bit_length())
        ref=bits.take(len(refs).bit_length())
        assert pos<d and ref<=len(refs)
        if not ref:
            body=tuple(bits.take(52) for _ in range(d-1))
        else:
            r=refs[ref-1]
            op=bits.take(2)
            if op==0:
                body=r
            elif op==1:
                assert len(r)==d-1
                body=tuple(w if bits.take(1) else bits.take(52) for w in r)
            elif op==2:
                body=tuple(r[bits.take((len(r)-1).bit_length())] if bits.take(1) else bits.take(52) for _ in range(d-1))
            else:
                shared=min(len(r),d-1)
                pre=bits.take(shared.bit_length())
                suffix=bits.take((shared-pre).bit_length())
                assert pre+suffix<=shared
                body=r[:pre]+tuple(bits.take(52) for _ in range(d-1-pre-suffix))+r[len(r)-suffix:]
        assert len(body)==d-1 and q not in body and len(set(body))==len(body)
        refs.append(body)
        answer.append((k,body[:pos]+(q,)+body[pos:]))
    bits.finish()
    return answer


def images(rows,q,anchors):
    if not rows:
        return {k:bytes(4) for k in range(RELATIVE+1)}
    frames={k:reply.image(rows,q,anchors,k) for k in range(FIRST)}
    for layout_id in range(N_LAYOUTS):
        raw=layout(rows,q,layout_id)
        cache={}
        for dct_id in range(N_DICTIONARIES):
            mode=FIRST+N_DICTIONARIES*layout_id+dct_id
            dct=dictionary(anchors,q,layout_id,dct_id)
            if dct not in cache:
                cache[dct]=deflate(raw,dct)
            frames[mode]=header(rows,mode)+cache[dct]
    frames[RELATIVE]=header(rows,RELATIVE)+encode_relative(rows,q,anchors)
    return frames


def decode(frame,widths,q,anchors):
    if frame==bytes(4) or frame[4]<FIRST:
        return reply.decode(frame,widths,q,anchors)
    n=int.from_bytes(frame[:4],"big")
    mode=frame[4]
    assert n and len(frame)>=5+8*n
    keys=[int.from_bytes(frame[5+8*i:13+8*i],"big") for i in range(n)]
    assert keys==sorted(set(keys))
    raw=frame[5+8*n:]
    if mode==RELATIVE:
        return undo_relative(raw,keys,widths,q,anchors)
    kind,dct=divmod(mode-FIRST,N_DICTIONARIES)
    assert 0<=kind<N_LAYOUTS
    return undo_layout(inflate(raw,dictionary(anchors,q,kind,dct)),keys,widths,q,kind)
