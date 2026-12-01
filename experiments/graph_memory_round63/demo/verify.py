"""Audit the local HTTP API against an independent reconstruction from the complete Git prefixes."""
from collections import Counter
from contextlib import contextmanager
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent


@contextmanager
def service(directory):
    process = subprocess.Popen([sys.executable,"-B","demo.py","serve","--port","0"],cwd=directory,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,text=True)
    try:
        url = process.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:"), url
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)
        process.stdout.close()


def get(url):
    with urlopen(url,timeout=10) as response:
        return response.read()


def blob_length(numbers):
    previous = -1
    total = 0
    for n in sorted(numbers):
        gap = n-previous-1
        total += max(1,(gap.bit_length()+6)//7)
        previous = n
    return total


def masks_hex(weights):
    result = []
    previous = -1
    for n in sorted(weights):
        gap = n-previous-1
        length = max(1,(gap.bit_length()+6)//7)
        for i in range(length):
            byte = (gap >> (7*i)) % 128
            result.append(byte+(128 if i<length-1 else 0))
        result.append(weights[n])
        previous = n
    return bytes(result).hex()


def scores(events,anchor):
    weights = Counter()
    count = Counter()
    for age,(_,_,members) in enumerate(reversed(events[-8:])):
        for f in members:
            if f != anchor:
                weights[f] += 2**(7-age)
                count[f] += 1
    return weights,count


def ordered(counts,pool,prior):
    return [[f,counts[f]] for f in sorted(pool,key=lambda f:(-counts[f],-prior[f],f))[:8]]


def check_state(reply,record,stream,ops,k):
    repo,step,anchor_path = record["project"],record["step"],record["anchor"]
    assert reply["case"] == record["id"] and reply["repo"] == repo and reply["advance"] == k
    assert reply["prefix"] == step and reply["query_sha"] == stream[step][0]
    assert reply["anchor"] == anchor_path
    catalog = {}
    events = []
    names = []
    for i,(sha,listing) in enumerate(stream[:step]):
        if len(listing)>64:
            listing=[]
        for path in listing:
            if path not in catalog:
                catalog[path] = len(catalog)
                names.append(path)
        events.append((i,sha,[catalog[p] for p in listing]))
    anchor = catalog[anchor_path]
    historical = [e for e in events if anchor in e[2]]
    all_events = events + [(step+j,"modeled",[anchor]) for j in range(k)]
    last = [e for e in all_events if anchor in e[2]][-8:]
    incident = [dict(age=a,step=i,sha=sha,paths=[names[f] for f in sorted(members)])
                for a,(i,sha,members) in enumerate(reversed(last))]
    assert reply["incident"] == incident
    assert [e["sha"] for e in incident].count("modeled") == k
    weights,count = scores(last,anchor)
    stale_weights,stale_count = scores(historical,anchor)
    prior = Counter(f for _,_,members in all_events[-32:] for f in members)
    pool = set(catalog.values())-{anchor}
    changed = {}
    for mode,c,stale in (("count",count,stale_count),("half",weights,stale_weights)):
        actual = reply["ranks"][mode]
        expected = ordered(c,pool,prior)
        reference = ordered(stale,pool,prior)
        assert actual["matched"] is True
        for key,pairs,mask in (("ranks",expected,weights),("naive",reference,stale_weights)):
            assert actual[key] == [dict(id=f,score=s,path=names[f],mask=mask[f]) for f,s in pairs]
        changed[mode] = sum(a!=b for a,b in zip(expected,reference,strict=True))
        assert actual["divergent"] == changed[mode]
        if k == 0:
            for representation in ("split_join","signatures"):
                assert expected == ops[representation]["rows"][step]["ranks"][mode]
    positive_events = [(i,members) for i,_,members in last if len(members)>1]
    direct = blob_length(weights)+len(weights)
    source = dict(join_blob=sum(blob_length(m) for _,m in positive_events),
                  join_integers=len(positive_events),join_rows=len(positive_events),
                  ref_input=blob_length(i for i,_ in positive_events),mask_blob=direct,
                  mask_rows=int(bool(weights)))
    assert reply["source"] == source
    assert reply["positive"] == dict(join_blob=direct,mask_blob=direct,bytes_hex=masks_hex(weights))
    if k==0:
        base = ops["split_join"]["rows"][step]
        sig = ops["signatures"]["rows"][step]
        assert source["join_blob"] == base["stats"]["source"]["blob_bytes"]
        assert source["join_rows"] == base["stats"]["source"]["rows"]
        assert source["ref_input"] == base["stats"]["source"]["ref_blob_input"]
        assert source["mask_blob"] == sig["stats"]["source"]["blob_bytes"]
        assert source["mask_rows"] == sig["stats"]["source"]["rows"]
        assert reply["positive"]["bytes_hex"] == sig["positive_mask"] == base["positive_mask"]
    if k == 8:
        assert not weights and not count and changed["count"] > 0 and changed["half"] > 0
    return dict(case=record["id"],advance=k,rows=len(last),positive_neighbors=len(weights),
                raw_bytes=[source["join_blob"],direct],differing_positions=changed)


def main():
    with gzip.open(HERE.parent/"panel/events.json.gz","rt",encoding="utf-8") as file:
        corpus = json.load(file)
    with gzip.open(HERE.parent/"signatures/operations.json.gz","rt",encoding="utf-8") as file:
        logs = json.load(file)
    before = sha256((HERE/"examples.sqlite").read_bytes()).hexdigest()
    results = []
    with service(HERE) as url:
        assert b"Eight changes of graph memory" in get(url)
        records=json.loads(get(url+"api/cases"))
        assert len(records)==3
        for record in records:
            for k in range(9):
                data=json.loads(get(url+f"api/state?case={record['id']}&advance={k}"))
                results.append(check_state(data,record,corpus[record["project"]],logs[record["project"]],k))
        for path,expected in (("api/state?case=w3lib&advance=9",400),
                              ("api/state?case=w3lib&advance=-1",400),
                              ("api/state?case=nope&advance=0",400),
                              ("api/state?case=w3lib&advance=oops",400),("unknown",404)):
            try:
                get(url+path)
            except HTTPError as exc:
                assert exc.code==expected
            else:
                raise AssertionError(path)
    assert sha256((HERE/"examples.sqlite").read_bytes()).hexdigest()==before
    receipt=dict(observed=3,simulated=24,rank_lists_checked=108,
                 independent_oracle="full raw prefixes plus modeled edits, integer arithmetic",
                 observed_receipts_checked=["split_join","signatures"],database_sha256=before,
                 rejected_http_requests=5,states=results)
    encoded=json.dumps(receipt,indent=2,ensure_ascii=False)+"\n"
    if "--record" in sys.argv:
        (HERE/"verification.json").write_bytes(encoded.encode("utf-8"))
    else:
        assert (HERE/"verification.json").read_bytes() == encoded.encode("utf-8")
    print("PASS: 27 independent states, 108 ranked lists, 3 paired observed receipts, 5 HTTP negatives.")


if __name__=="__main__":
    main()
