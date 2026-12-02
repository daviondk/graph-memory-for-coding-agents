"""Adversarial, synthetic-only audit of the published 26-byte coding API."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import random
import sqlite3
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"codec"))
import tagcodec as candidate

MODES=("Xor","Fixed5","Adaptive","Fixed8","Partial")
MAX=(1<<52)-1
PART=(42,42,42,41,41)
DOMAIN=(0,32,64,127,(1<<41),(1<<42)+32,MAX)


def require(check,label):
    if not check:
        raise AssertionError(label)


def widths(mode,words):
    if mode=="Partial":
        return PART
    if mode in ("Xor","Fixed5","Fixed8"):
        return {"Xor":0,"Fixed5":5,"Fixed8":8}[mode]
    # Independent decision tree. A new plane leaves room for 2, 1 or 0
    # ordinal bits at widths 6, 7 or 8, respectively.
    for t,allowed in ((5,4),(6,2),(7,1)):
        if max(Counter(x%(2**t) for x in words).values())>allowed:
            return t
    return 8


def bitblob(fields):
    """Concatenate individual low-order bits, then build each physical byte separately."""
    bits=[(value>>b)&1 for value,width in fields for b in range(width)]
    return bytes(sum(bit<<j for j,bit in enumerate(bits[i:i+8])) for i in range(0,len(bits),8))


def reference(mode,words):
    width=widths(mode,words)
    ws=width if isinstance(width,tuple) else (width,)*5
    tags=tuple(x%(2**n) for x,n in zip(words,ws,strict=True))
    if mode=="Partial":
        state=list(zip(tags,ws))
        missing=None
    else:
        init=5 if mode=="Adaptive" else width
        state=[(x%(2**init),init) for x in words]
        for plane in range(init,width):
            state.extend(((x>>plane)&1,1) for x in words)
        delta=[(x^words[0])>>width for x in words[1:]]
        state.extend((x,52-width) for x in delta[:3])
        state.append((delta[3]>>width,52-2*width))
        missing=delta[3]%(2**width)
    require(sum(n for _,n in state)==208,"reference code arity")
    positive=[]
    for j,q in enumerate(words):
        hits=tuple(i for i in range(5) if q%(2**ws[i])==tags[i])
        ordinal=hits.index(j)
        # ceil(log2 c), for five positions without floating-point operations.
        index_bits=(0,0,1,2,2,3)[len(hits)]
        fields=[(ordinal,index_bits)]
        if mode=="Partial":
            fields += [(words[i]>>ws[i],52-ws[i]) for i in range(5) if i!=j]
        else:
            fields.append((missing,width))
        positive.append((bitblob(fields),sum(n for _,n in fields)))
    return width,ws,tags,bitblob(state),positive


def bad(f):
    try:
        f()
    except ValueError:
        return
    raise AssertionError("invalid input accepted")


def cases():
    for words in permutations(DOMAIN,5):
        yield "small",words,DOMAIN
    for copies in range(1,6):
        low=[0]*copies+list(range(1,6-copies))
        for offset in range(5):
            bits=low[offset:]+low[:offset]
            yield "cardinality",tuple(((i+1)<<44)|v for i,v in enumerate(bits)),(0,MAX)
    for bit in range(52):
        p=1<<bit
        vals=list(dict.fromkeys((0,MAX,p,MAX^p,(p+1)&MAX,15,32,63,127,255)))[:5]
        for shift in range(5):
            yield "edges",tuple(vals[shift:]+vals[:shift]),(p,0,MAX)
    # Independent seeds. Deliberately force late tag-plane splits or complete
    # collisions. Upper bits keep the actual five file identifiers distinct.
    patterns=((0,32,64,96,128),(0,0,0,1,2),(0,0,1,2,3),
              (0,1,2,3,4),(255,255,255,255,255),(0,64,32,96,1),
              (1,129,33,65,97),(31,63,127,255,15))
    for seed in range(512):
        rng=random.Random(84041200+seed)
        old=rng.sample(range(1<<44),5)
        if seed%9==8:
            base=rng.getrandbits(41)
            high=rng.sample(range(2048),5)
            words=tuple((u<<41)|base for u in high)
        else:
            lo=[(a+seed//9)%256 for a in patterns[seed%9]]
            words=tuple((h<<8)|a for h,a in zip(old,lo))
        yield "seed",words,tuple(rng.getrandbits(52) for _ in range(3))


def test(verify):
    counts=Counter()
    modes={m:Counter() for m in MODES}
    shape={m:Counter() for m in MODES}
    actual_sizes={m:Counter() for m in MODES}
    blob_limits={m:Counter() for m in MODES}
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE posting(file INTEGER PRIMARY KEY, reply BLOB NOT NULL)")
        for family,words,probes in cases():
            counts[family]+=1
            for mode in MODES:
                w,ws,tags,expected,replies=reference(mode,words)
                code,payloads=candidate.encode(mode,words)
                require(len(code)==26 and code==expected,"content and size of local code")
                require(candidate.read_tags(mode,code)==(w,tags),"tag planes/dynamic width")
                require(tuple(p[0] for p in replies)==payloads,"exact per-index BLOB including padding")
                db.execute("DELETE FROM posting")
                db.executemany("INSERT INTO posting VALUES (?,?)",zip(words,payloads))
                more={q^(1<<42) for q in words}|{q^1 for q in words}|{MAX,0}
                if family=="small":
                    more.update(DOMAIN)
                all_queries=sorted(set(words)|set(probes)|more)
                for q in all_queries:
                    poss=tuple(i for i in range(5) if q%(2**ws[i])==tags[i])
                    seen=candidate.candidates(mode,code,q)
                    require(seen==poss,"candidate positions")
                    positive=q in words
                    if positive:
                        require(words.index(q) in seen,"false local rejection")
                    row=db.execute("SELECT reply,typeof(reply),length(reply) FROM posting WHERE file=?",(q,)).fetchone() if seen else None
                    if positive:
                        j=words.index(q)
                        blob,bits=replies[j]
                        require(row==(blob,"blob",(bits+7)//8),"SQLite payload length/type")
                        tag="partial" if mode=="Partial" else str(w)
                        shape[mode][tag+"/"+str(len(poss))]+=1
                        actual_sizes[mode][str(row[2])]+=1
                        blob_limits[mode][str(bits)]+=1
                    else:
                        require(row is None,"archive returned false member")
                    received=candidate.recover(mode,code,q,row[0] if row is not None else None)
                    require(received==(words if positive else ()),"complete ordered response")
                    metric=modes[mode]
                    metric["queries"]+=1
                    metric["members" if positive else "nonmembers"]+=1
                    metric["nonmember_rejected_locally"]+=not positive and not seen
                    metric["nonmember_checked_in_SQL"]+=not positive and bool(seen)
                    metric["sql_queries"]+=bool(seen)
        for mode in MODES:
            for invalid in ((0,1,2,3),(0,1,1,2,3),(-1,1,2,3,4),(MAX+1,1,2,3,4)):
                bad(lambda: candidate.encode(mode,invalid))
            code,reply=candidate.encode(mode,(0,1,2,3,MAX))
            for invalid in (-1,MAX+1):
                bad(lambda: candidate.candidates(mode,code,invalid))
            for wrong in (code[:-1],code+b"\x00"):
                bad(lambda: candidate.read_tags(mode,wrong))
            for wrong in (reply[0][:-1],reply[0]+b"\x00"):
                bad(lambda: candidate.recover(mode,code,0,wrong))
    require(set(shape["Adaptive"])>={"5/5","6/3","6/4","7/2","8/1"},"adaptive collision boundary coverage")
    require(set(shape["Fixed8"])>={f"8/{c}" for c in range(1,6)},"all Fixed8 cardinalities")
    require(set(shape["Partial"])>={f"partial/{c}" for c in range(1,6)},"all partial cardinalities")
    require(set(actual_sizes["Adaptive"])=={"1"} and set(actual_sizes["Fixed8"])=={"1","2"} and
            set(actual_sizes["Partial"])=={"6"},"actual reply sizes")
    obj=dict(source_sha256=sha256(Path(candidate.__file__).read_bytes()).hexdigest(),source_cases=dict(counts),
             queries={m:dict(v) for m,v in modes.items()},positive_tag_width_and_multiplicity=shape,
             positive_blob_bytes=actual_sizes,positive_payload_bits=blob_limits,
             tested_malformed_inputs_per_mode=10,local_bits=208,sqlite_version=sqlite3.sqlite_version)
    packed=(json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
    path=HERE/"results.json"
    if verify:
        require(path.read_bytes()==packed,"published oracle counts")
    else:
        with path.open("xb") as f:
            f.write(packed)
    print(dict(counts),"queries across modes",sum(v["queries"] for v in modes.values()),"false rejections: 0")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    test(cli.parse_args().verify)
