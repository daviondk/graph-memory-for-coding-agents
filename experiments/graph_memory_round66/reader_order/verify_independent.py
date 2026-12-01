"""Independently recover file identities and primary counts from raw digit receipts."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
OLD=EXP/"graph_memory_round65/reader"


def load(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix==".gz" else raw)


def reconstruct(folder):
    saved=load(folder/"seal.json")
    for key, name in (("packs","packs.json"),("answers","answers.jsonl"),("hardware","hardware.json")):
        assert sha256((folder/name).read_bytes()).hexdigest()==saved[key]
    p=load(folder/"packs.json")
    a={r["pack"]:r for r in map(json.loads,(folder/"answers.jsonl").read_bytes().splitlines())}
    assert set(a)==set(p["packs"])
    for k,obj in a.items():
        assert obj["prompt_sha256"]==p["packs"][k]["token_sha256"]
    out={}
    for q,issue in p["issues"].items():
        for arm,card in issue["modes"].items():
            seq=tuple(card["paths"])
            digit=a[card["pack"]]["digit"]
            out[q,arm]=(seq,None if digit is None else seq[digit-1])
    return out


if __name__=="__main__":
    orig=reconstruct(OLD)
    rev=reconstruct(HERE)
    golden=load(EXP/"graph_memory_round64/external/article-labels.json.gz")["rows"]
    metrics=load(HERE/"results.json")
    sums=Counter(); paired=Counter(); unique={}
    for q,arm in orig:
        paths,y=orig[q,arm]
        back,z=rev[q,arm]
        assert paths==back[::-1]
        assert unique.setdefault((q,paths),(y,z))==(y,z)
        sums[arm,"original"]+=y in golden[q]
        sums[arm,"reversed"]+=z in golden[q]
        sums[arm,"stable"]+=y==z and y is not None
    for q,g in golden.items():
        first=int(orig[q,"direct_history"][1] in g)-int(orig[q,"direct"][1] in g)
        reverse=int(rev[q,"direct_history"][1] in g)-int(rev[q,"direct"][1] in g)
        paired["original",first]+=1
        paired["reversed",reverse]+=1
        paired["interaction",reverse-first]+=1
    for arm,m in metrics["modes"].items():
        assert m["original"]==sums[arm,"original"] and m["reversed"]==sums[arm,"reversed"]
        assert m["stability"]["same_path"]==sums[arm,"stable"]
    for key,contrast in metrics["contrasts"]["direct_history-direct"].items():
        counts={str(x):n for (order,x),n in paired.items() if order==key}
        assert contrast["delta_counts"]==counts
        assert abs(contrast["query"]["point"]-sum(int(x)*n for x,n in counts.items())/87)<1e-14
    assert len(unique)==166 and len(orig)==len(rev)==435
    assert sum(y==z and y is not None for y,z in unique.values())==metrics["unique"]["same_path"]
    print("Independently recovered both choices on all 435 arm pairs, 166 unique lists and three paired contrasts.")
