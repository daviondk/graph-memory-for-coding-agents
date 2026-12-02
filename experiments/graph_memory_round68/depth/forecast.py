"""Join frozen target-free rankings. The candidate IDs are indices into each native top-20."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
CAL=HERE.parent/"calibration"
sys.path.insert(0,str(CAL))
from prepare_dev import dev,read,write

def sha(path):
    return sha256(path.read_bytes()).hexdigest()

def main(verify):
    source=CAL/"ranks.json.gz"
    old_seal=read(CAL/"seal.json")["sha256"]
    assert sha(source)==old_seal["graph_memory_round68/calibration/ranks.json.gz"]
    source_rows=read(source)
    result={}
    for system,rows in source_rows.items():
        assert len(rows)==181 and not any(dev(q) for q in rows)
        result[system]={}
        for q,row in rows.items():
            raw=row["orders"]
            prefix=raw["path_history"][:5]
            used=set(prefix)
            orders=dict(raw)
            for name,order in raw.items():
                res=prefix+[i for i in order if i not in used]
                assert sorted(res)==list(range(20)) and res[:5]==prefix
                orders["prefix_"+name]=res
            assert orders["prefix_path_history"]==raw["path_history"]
            result[system][q]=dict(repo=row["repo"],orders=orders)
    out=HERE/"ranks.json.gz"
    if verify:
        assert read(out)==result
    else:
        write(out,result)
    artifacts=[HERE/"PROTOCOL_RU.md",Path(__file__).resolve(),out,source]
    seal=dict(sha256={p.relative_to(HERE.parent).as_posix():sha(p) for p in artifacts},
              panels=sorted(result),n_per_panel=181,orders_per_row=14)
    if verify:
        assert read(HERE/"seal.json")==seal
    else:
        write(HERE/"seal.json",seal)
    print(sha(out))

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
