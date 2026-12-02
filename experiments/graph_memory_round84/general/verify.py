"""Rebuild forecasts, both SQLite paths, independent synthetic byte fixtures and earlier controls."""
from itertools import permutations
import random

from grade_general import grade, replay
from routes import EXTRA, HERE, MODES, forecasts, load, previous, seal, store, wide
import json


def reference(words, which):
    """Slow, independent derivation as strings in transmission order."""
    d = len(words)
    excess = 52*(d-5)
    limit = (excess + (d-1).bit_length() + 7)//8 + which
    depth = min(208//d, 52, 8*limit-excess-(d-1).bit_length())
    tags = lambda n: tuple(x % (2**n) for x in words)
    little = lambda v,n: format(v, "0"+str(n)+"b")[::-1] if n else ""
    planes = "".join(little(v,depth) for v in tags(depth))
    while depth < 52 and (depth+1)*d <= 208:
        buckets = tags(depth)
        largest = max(buckets.count(value) for value in set(buckets))
        if excess + depth + 1 + (largest-1).bit_length() > 8*limit:
            break
        planes += "".join(str(x//(2**depth)%2) for x in words)
        depth += 1
    deltas = "".join(little((words[0]^x)//(2**depth),52-depth) for x in words[1:])
    count = 208 - len(planes)
    def packed(bits):
        padded = bits + "0"*((-len(bits))%8)
        return bytes(int(padded[i:i+8][::-1],2) for i in range(0,len(padded),8))
    sketch = packed(planes+deltas[:count])
    tags_l = tags(depth)
    answers = []
    for j,x in enumerate(words):
        matches = [i for i in range(d) if tags_l[i]==tags_l[j]]
        prefix = little(matches.index(j),(len(matches)-1).bit_length())
        answers.append(packed(prefix+deltas[count:]))
    return sketch, answers, depth, limit


def check_source(words):
    count = 0
    for extra in (0,1):
        want, answers, depth, limit = reference(words,extra)
        code, state = wide.sketch(words,extra)
        assert code == want and len(code)==26
        t,tags,_ = wide.inspect(code,len(words),extra)
        assert t==depth and limit==wide.budget(len(words),extra)
        assert len(words)<=208 or t==0
        for j,q in enumerate(words):
            reply = wide.reply(state,j)
            assert reply==answers[j] and len(reply)<=limit and tags[j]==(q%2**t)
            assert wide.recover(code,len(words),q,reply,extra)==words
            count += 1
    return count


def reject(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("malformed fixture accepted")


def fixtures():
    counts = 0
    for words in permutations((0,1,2,256,512,1024),5):
        counts += check_source(words)
    rand = random.Random(840625)
    for d in (5,6,7,8,16,19,20,26,52,104,207,208,209,211):
        for colliding in (False,True):
            # Keep all words distinct and high-valued. In the collision branch low 26 bits tie.
            seq = tuple(rand.sample(range(1 << (26 if colliding else 52)), d))
            words = tuple(x << 26 for x in seq) if colliding else seq
            counts += check_source(words)
    words = (0,256,512,1,2)
    code,state = wide.sketch(words,0)
    payload = wide.reply(state,0)
    assert state[1].count(0)==3
    reject(lambda: wide.recover(code,5,0,bytes([payload[0] | 3]),0))
    reject(lambda: wide.recover(code,5,0,payload+b"\x00",0))
    reject(lambda: wide.recover(code,5,0,b"",0))
    near,aligned = wide.sketch(tuple(range(18)),0)
    data = wide.reply(aligned,0)
    ordinal_bits = (aligned[1].count(aligned[1][0])-1).bit_length()
    if (aligned[-1]+ordinal_bits)%8:
        reject(lambda: wide.recover(near,18,0,data[:-1]+bytes([data[-1]|128]),0))
    reject(lambda: wide.recover(code,5,3,payload,0))
    rows = [((),[(1,0)]),((7,),[]),((1,2),[(2,7)]),((1,2,3),[]),((1,3,7,5),[]),
            (words,[(3,0),(4,128),(5,7)]),(tuple(range(6)),[(6,1),(7,7000)]),
            (words,[(8,0),(9,2)]),(tuple(range(209)),[(10,0),(11,208),(12,999)])]
    data = replay(rows,computed=True)
    assert data["demand"]["empty"]>=2 and data["demand"]["old_only"]>=1 and data["demand"]["multiple"]>=1
    return counts


def main():
    count = fixtures()
    assert load("seal.json") == seal()
    store("forecasts.json.gz",forecasts(),True)
    ledger,results = grade()
    store("ledger.json.gz",ledger,True)
    store("results.json.gz",results,True)
    old = json.loads((HERE.parent/"history"/"results.json").read_bytes())
    for panel,r in results.items():
        for m in ("Fused","Adaptive","UniformParts"):
            prior = old[panel]["methods"][m]
            metrics = r["modes"][m]["metrics"]
            for k,previous_key in (("sql","sql"),("modeled_bytes","modeled_bytes"),("rows","return_rows"),
                                   ("blob_bytes","blob_bytes"),("client_bytes","client_bytes")):
                assert prior.get(previous_key,0) == metrics.get(k,0)
    print(f"Verified {count} independent synthetic replies, {len(ledger)} sessions, five pooled arms, "
          "Cursor3 computed SQL wire bytes, all previous controls and the project intervals.")


if __name__ == "__main__":
    main()


