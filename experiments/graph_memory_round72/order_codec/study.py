"""Measure serialized alternatives and exhaustively test the decoded top-three answers."""
from collections import Counter
from hashlib import sha256
import sys
from encode import HERE, encode, fields, decode, varint_filtered, old_decode
sys.path.insert(0,str(HERE.parent))
from io72 import save
from build import inputs
from cohorts import compile_memory
from evaluate import prepare,reference


def records(es):
    raw={p for _,ps in es for p in ps}
    anchors,reachable=fields(es)
    cohort={p for by in compile_memory(es,3)["groups"].values() for row in by.values() for _,p in row}
    assert reachable<=cohort<=raw
    alternatives={}
    stats={}
    for name,pool,anchor in (("ordered_raw",raw,None),("ordered_cohort",cohort,None),
                             ("ordered_exact",reachable,None),("tail",reachable,anchors)):
        alternatives[name],stats[name]=encode(es,pool,anchor)
    mode=min(("ordered_exact","tail"), key=lambda name:len(alternatives[name]))
    inspected=dict(**{name:len(blob) for name,blob in alternatives.items()}, optimized=len(alternatives[mode]),
                   varint_exact=len(varint_filtered(es,reachable)), cells=sum(len(ps) for _,ps in es),
                   anchors=sum(map(len,anchors)),filtered_cells=sum(p in reachable for _,ps in es for p in ps),
                   tail_eligible_rows=stats["tail"]["eligible_rows"],tail_chosen_rows=stats["tail"]["chosen_rows"],
                   optimized_used_tail=int(mode=="tail"),records=1)
    for name,part in stats.items():
        for key in ("header","dictionary","widths","body"):
            inspected[name+"_"+key]=part[key]
    return alternatives,inspected


def synthetic():
    # A filename can be an original winner although its position in a later wide row is immaterial.
    others=[1,2,3]
    files=list(range(4,16))
    es=[(4,[p,*others]) for p in files]+[(len(others+files),others+files[::-1])]
    enc,stats=records(es)
    src=prepare(es)
    variants={name:prepare(decode(blob)) for name,blob in enc.items()}
    for mask in range(1<<len(es)):
        actual=reference(src,mask)[:3]
        assert all(reference(plan,mask)[:3]==actual for plan in variants.values())
    a=reference(prepare([(4,[1,2,3,4])]),1)[:3]
    b=reference(prepare([(4,[4,3,2,1])]),1)[:3]
    assert a!=b
    return dict(stats=stats,worlds=1<<len(es),illegal_reorder=[a,b])


def study():
    totals={}
    ledger=[]
    world_counts=Counter()
    payload=bytearray()
    for run,sid,history,points in inputs():
        whole,info=records(history)
        save_record(totals,ledger,payload,run,sid,"session",len(history),whole,info)
        session_states={name:decode(blob) for name,blob in whole.items()}
        for stop,es in points:
            blobs,data=records(es)
            save_record(totals,ledger,payload,run,sid,"window",stop,blobs,data)
            start=stop-len(es)
            candidates={
                "window/"+name:prepare(decode(blob)) for name,blob in blobs.items()
            }
            candidates.update({"session/"+name:prepare(rows[start:stop]) for name,rows in session_states.items()})
            raw=prepare(es)
            for mask in range(1<<len(es)):
                oracle=reference(raw,mask)[:3]
                assert all(reference(candidate,mask)[:3]==oracle for candidate in candidates.values())
            world_counts[run]+=1<<len(es)
    return dict(panels=totals,worlds=world_counts,answers=sum(world_counts.values())*8,synthetic=synthetic(),
                bytes_sha256=sha256(payload).hexdigest()),ledger,payload


def save_record(totals,ledger,payload,run,sid,scope,stop,enc,counts):
    for key in (run+"/"+scope,"all/"+scope):
        totals.setdefault(key,Counter()).update(counts)
    slices={}
    for kind,blob in enc.items():
        slices[kind]=[len(payload),len(blob)]
        payload.extend(blob)
    ledger.append(dict(run=run,session=sid,scope=scope,stop=stop,frames=slices,counts=counts))


if __name__=="__main__":
    import gzip
    verify="--verify" in sys.argv
    res,ledger,payload=study()
    save(HERE/"results.json",res,verify)
    save(HERE/"frames.json.gz",ledger,verify)
    path=HERE/"records.bin.gz"
    if verify:
        assert gzip.decompress(path.read_bytes())==payload
    else:
        path.write_bytes(gzip.compress(bytes(payload),mtime=0))
    print(res["panels"]["all/session"],res["synthetic"]["stats"],res["worlds"])
