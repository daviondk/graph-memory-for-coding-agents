"""Materialize future Read labels only after the published prediction seal."""
import gzip
import json
from catalog import DEFAULT_CACHE, HERE, digest, packed
from observations import frozen_r64


def main():
    seal=json.loads((HERE/"prediction_seal.json").read_bytes())
    raw=(DEFAULT_CACHE/"observed_to_catalog.json").read_bytes()
    assert digest(raw)==seal["observed_id_map_sha256"]
    mapping=json.loads(raw)
    rows=[]
    for sid,ref in sorted(frozen_r64().items()):
        if ref.get("excluded"):
            continue
        for ep,run in enumerate(ref["episodes"]):
            observed=set()
            for t,(current,target) in enumerate(zip(run,run[1:])):
                observed.add(current)
                rows.append(dict(session=sid,episode=ep,step=t,next_read=mapping[sid][str(target)],
                                 novel=target not in observed))
    assert len(rows)==seal["rows"]==528
    (HERE/"labels.json.gz").write_bytes(packed(rows))


if __name__=="__main__":
    main()
