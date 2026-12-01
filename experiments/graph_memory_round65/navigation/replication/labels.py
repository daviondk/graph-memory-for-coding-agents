"""Materialize target steps and IDs from the previously sealed source-index map after prediction publication."""
import gzip
import json
from pathlib import Path
from trees import CACHE,HERE
from catalog import digest,packed

def main():
    seal=json.loads((HERE/"prediction_seal.json").read_bytes())
    raw=(CACHE/"observed.json.gz").read_bytes()
    assert digest(raw)==seal["observations_sha256"]
    rows=[]
    for key,seq in sorted(json.loads(gzip.decompress(raw)).items()):
        issue,actor=key.split("/")
        seen=set()
        for cur,nxt in zip(seq,seq[1:]):
            ist,_,a=cur
            jst,kind,target=nxt
            assert ist<jst and a!=target
            seen.add(a)
            rows.append(dict(issue=issue,actor=actor,source_step=ist,target_step=jst,target_kind=kind,target=target,novel=target not in seen))
    assert len(rows)==seal["queries"]
    (HERE/"labels.json.gz").write_bytes(packed(rows))

if __name__=="__main__":
    main()
