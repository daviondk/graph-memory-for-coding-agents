"""An interned exact working set plus ordered sketches of the evicted sources."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"controls"))
from compare import InternPool
from row_storage import summarize_query, tag_hit
from cache import integer, take
from routes import previous, wide


def base_code(words):
    return previous.raw(words) if len(words)<=4 else wide.sketch(words,1)[0]


class Hybrid(InternPool):
    def __init__(self, mode):
        super().__init__(128)
        self.mode=mode
        self.sketches=[]

    def extent(self, full, image):
        if len(full)==len(self.widths):
            return len(image)
        # When full is empty there is no inner image or inner-length field.
        prefix=1+(len(integer(len(image))) if full else 0)
        base=self.cap-self.extra
        removed=sum(min(26,(self.widths[k]*52+7)//8) for k,_ in full)
        return prefix+len(image)+base-removed

    def serialize(self):
        missing=[s for s in self.sketches if s is not None]
        if not missing:
            return self.image
        prefix=b"\x03"+integer(len(self.image))+self.image if self.image else b"\x02"
        return prefix+b"".join(missing)

    def try_layout(self, rows):
        self.metrics["candidate_encodes"]+=1
        self.metrics["candidate_words"]+=sum(self.widths[k] for k,_ in rows)
        image=self.pack(rows)
        return self.extent(rows,image),image

    def admit(self, key, words):
        rows=[(k,v) for k,v in self.unpack() if k!=key]
        rows.append((key,previous.raw(words)))
        size,candidate=self.try_layout(rows)
        while size>self.cap:
            drop=0
            if self.mode=="MaxSaving":
                # When no deletion immediately pays, continue toward the feasible all-sketch state.
                sizes=[self.try_layout(rows[:j]+rows[j+1:])[0] for j in range(len(rows))]
                drop=sizes.index(min(sizes))
            old,raw=rows.pop(drop)
            self.sketches[old]=base_code(previous.unraw(raw,self.widths[old]))
            self.metrics["evictions"]+=1
            size,candidate=self.try_layout(rows)
        for k,_ in rows:
            self.sketches[k]=None
        self.image=candidate
        assert size==len(self.serialize())<=self.cap
        self.metrics["peak_client"]=max(self.metrics["peak_client"],size)

    def write(self, words):
        old=self.serialize()
        self.cap+=min(26,(len(words)*52+7)//8)
        self.widths.append(len(words))
        self.sketches.append(base_code(words))
        self.admit(len(self.widths)-1,words)
        self.note_change(old)

    def note_change(self, old):
        new=self.serialize()
        if new!=old:
            self.metrics["state_bytes_written"]+=len(new)

    def read(self, q, archive):
        old=self.serialize()
        retained=self.unpack()
        self.metrics["reads"]+=1
        if len(retained)==len(self.widths):
            self.metrics["all_resident_reads"]+=1
        found={}
        for k,raw in retained:
            w=previous.unraw(raw,self.widths[k])
            if q in w:
                found[k]=w
        mask=False
        for k,code in enumerate(self.sketches):
            if code is None:
                continue
            d=self.widths[k]
            if d<=4:
                w=previous.unraw(code,d)
                if q in w:
                    found[k]=w
            elif not mask:
                mask=tag_hit("PlusByte",code,d,q)
        if mask:
            records=archive.query(q)
            summarize_query(records,{k for k,_ in retained},self.metrics)
            for source,body in records:
                k=int.from_bytes(source,"big")
                code=self.sketches[k]
                if code is None:
                    assert k in found
                    code=base_code(found[k])
                row=wide.recover(code,self.widths[k],q,body,1)
                assert k not in found or found[k]==row
                found[k]=row
        for k,w in sorted(found.items()):
            self.admit(k,w)
        self.note_change(old)
        return sorted(found.items())


def restore(state, widths):
    """Parse only the charged bytes and the common catalog. Return exact rows and base codes."""
    if not widths:
        assert not state
        return [],[]
    first=state[0]
    offset=0
    if first in (0,1):
        pool=state
        offset=len(state)
    elif first==2:
        pool=b""
        offset=1
    else:
        assert first==3
        length,offset=take(state,1)
        pool=state[offset:offset+length]
        offset+=length
    decoder=InternPool(128)
    decoder.image=pool
    decoder.widths=widths
    rows=decoder.unpack()
    ids={k for k,_ in rows}
    assert len(ids)==len(rows)
    parts=[]
    for k,d in enumerate(widths):
        if k in ids:
            parts.append(None)
        else:
            n=min(26,(d*52+7)//8)
            parts.append(state[offset:offset+n])
            assert len(parts[-1])==n
            offset+=n
    assert offset==len(state)
    return rows,parts
