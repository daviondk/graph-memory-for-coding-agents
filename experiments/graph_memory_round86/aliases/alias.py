"""Online exact aliases for immutable source lists; no server-side identity service."""

import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EDGES = HERE.parent / "edges"
sys.path.insert(0,str(EDGES))
from graph_codec import cold, integer, previous, take

# Reuse both physical SQL plans and their frozen wire format without module-name ambiguity.
spec=importlib.util.spec_from_file_location("r86_edge_replay", EDGES/"replay.py")
edges=importlib.util.module_from_spec(spec)
spec.loader.exec_module(edges)
push=edges.push
from wire import Predicate, choices, choose, parse_rows, row_bytes


def base(width):
    return min(26, (52*width+7)//8)


def header(aliases):
    if not aliases:
        return b""
    body=bytearray(b"\x06"+integer(len(aliases)))
    last=-1
    for key,ref in sorted(aliases.items()):
        body += integer(key-last)+integer(key-ref-1)
        last=key
    return bytes(body)


def unpack_header(state, widths):
    if not state or state[0]!=6:
        return {},0
    count,offset=take(state,1)
    aliases={}
    key=-1
    for _ in range(count):
        gap,offset=take(state,offset)
        distance,offset=take(state,offset)
        key+=gap
        ref=key-distance-1
        assert gap>0 and 0<=ref<key<len(widths) and ref not in aliases and widths[key]==widths[ref]
        aliases[key]=ref
    assert header(aliases)==state[:offset]
    return aliases,offset


class Aliases:
    def __init__(self, mode, budget, state=b"", widths=()):
        self.mode=mode
        self.budget=budget
        self.widths=list(widths)
        self.aliases,used=unpack_header(state, self.widths)
        self.keys=[k for k in range(len(widths)) if k not in self.aliases]
        extra=self.budget+sum(base(widths[k]) for k in self.aliases)-used
        physical="GraphLRU" if mode=="AliasGraph" else "HybridLRU"
        self.inner,_=cold(physical,state[used:],[widths[k] for k in self.keys],extra)
        assert self.image()==state and len(state)<=budget+sum(map(base,self.widths))

    def image(self):
        return header(self.aliases)+self.inner.serialize()

    def exact_duplicate(self, words):
        full=dict(self.inner.unpack())
        for ordinal,key in enumerate(self.keys):
            if self.inner.widths[ordinal]!=len(words):
                continue
            body=full.get(ordinal)
            if body is None and len(words)<=4:
                body=self.inner.sketches[ordinal]
            if body is not None and previous.unraw(body,len(words))==words:
                return ordinal,key
        return None

    def write(self, words):
        key=len(self.widths)
        match=self.exact_duplicate(words)
        self.widths.append(len(words))
        if match is not None:
            ordinal,ref=match
            before=len(header(self.aliases))
            proposed=dict(self.aliases)
            proposed[key]=ref
            left=base(len(words))-(len(header(proposed))-before)
            if left>=0:
                self.aliases=proposed
                self.inner.extra+=left
                self.inner.cap+=left
                self.inner.admit(ordinal,words)
                return
        self.keys.append(key)
        self.inner.write(words)

    def read(self, q, archive, filtered, meter):
        local_ord,maybe_ord=push.classify(self.inner,q)
        local={self.keys[o]:w for o,w in local_ord.items()}
        maybe={self.keys[o] for o in maybe_ord}
        known=dict(local)
        unknown_copies=set()
        for key,ref in self.aliases.items():
            if ref in local:
                known[key]=local[ref]
            elif ref in maybe:
                unknown_copies.add(key)
        resolved=dict(local)
        if maybe:
            if not filtered:
                predicate=Predicate(0)
            elif not unknown_copies:
                predicate=choose(q,maybe,known)
            else:
                allowed=[p for p in choices(maybe,known) if all(not p.admits(k) for k in unknown_copies)]
                def cost(p):
                    return len(p.packet(q))+sum(row_bytes(w) for k,w in known.items() if p.admits(k)),p.code
                predicate=min(allowed,key=cost)
            assert all(predicate.admits(k) for k in maybe)
            request=predicate.packet(q)
            response=archive.exchange(request)
            records=parse_rows(response)
            meter.update(sql=1,request=len(request),response=len(response),rows=len(records),
                         blob=sum(len(b) for _,b in records),extra_request=len(request)-10,
                         remote_aliases=sum(k in self.aliases for k,_ in records))
            for key,body in records:
                line=previous.unraw(body,self.widths[key])
                ref=self.aliases.get(key,key)
                assert q in line and (ref not in resolved or resolved[ref]==line)
                resolved[ref]=line
        found=dict(resolved)
        for key,ref in self.aliases.items():
            if ref in resolved:
                found[key]=resolved[ref]
        ordinals={key:o for o,key in enumerate(self.keys)}
        for key,line in sorted(found.items()):
            self.inner.admit(ordinals[self.aliases.get(key,key)],line)
        return sorted(found.items())
