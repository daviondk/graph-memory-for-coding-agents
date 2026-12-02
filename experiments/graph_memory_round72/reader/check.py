"""Independent offline replay from the original RRF/relationship audit and digit logs."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys


HERE=Path(__file__).resolve().parent
RETR=HERE.parent/"retrieval"


def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def audit(verify):
    packs=read(HERE/"packs.json.gz")
    receipts=read(HERE/"output-seal.json")
    for filename,h in receipts.items():
        assert digest((HERE/filename).read_bytes())==h
    official_rank=read(RETR/"predictions.json.gz")
    official_grade=read(RETR/"per-target.json.gz")
    prediction=read(HERE/"per-target.json.gz")
    reported=read(HERE/"results.json")
    runtime=read(HERE/"runtime.json")
    response={}
    tokens=[]
    for line in (HERE/"answers.jsonl").read_bytes().splitlines():
        value=json.loads(line)
        key=value["pack"]
        assert key not in response and value["input_tokens"]>0 and len(value["prompt_sha"])==64
        if value["digit"] is not None:
            assert 1<=value["digit"]<=5 and value["timings"]["cache_n"]==0
            assert value["timings"]["prompt_n"]==value["input_tokens"]
            assert value["timings"]["predicted_n"]==value["output_tokens"]
        response[key]=value["digit"]
        tokens.append(value["input_tokens"])
    assert sorted(response)==sorted(packs["packs"])
    assert min(tokens)==runtime["min_tokens"] and max(tokens)==runtime["max_tokens"]
    modes=["rrf","text","recent","selected"]
    ranks={k:[] for k in modes}
    checks=Counter()
    for q,c in packs["queries"].items():
        numbers=official_rank["queries"][q]["rrf"]
        order=[official_rank["docids"][j] for j in numbers]
        original=official_grade[q]
        positives={official_rank["docids"][j] for j in original["positive"]}
        before=min(order.index(d)+1 for d in positives)
        assert before==original["arms"]["rrf"]
        assert set(c["slots"])==set(order[:5]) and c["native"]==order[:5]
        assert c["slots"]==sorted(order[:5],key=lambda d:digest(("r72-card-order/"+q+"/"+d).encode()))
        if c["allowed"]:
            sizes={packs["packs"][p]["chars"] for p in c["packs"].values()}
            assert len(sizes)==1 and len(c["action_ends"])==len(c["extra_char_budget"])==5
            assert sum(a!=b for a,b in c["action_ends"])==c["different_actions"]
            checks["equal_width_comparisons"]+=1
        else:
            assert c["packs"]=={}
            checks["common_fallback"]+=1
        for mode in modes:
            selected=response.get(c["packs"].get(mode))
            chosen=c["slots"][selected-1] if selected else order[0]
            # Rank-shift identity for moving one non-gold document from below the first positive.
            rank=1 if chosen in positives else before+int(order.index(chosen)+1>before)
            result=prediction[q]["arms"][mode]
            assert result["rank"]==rank and result["chosen"]==chosen
            ranks[mode].append(rank)
            checks["rank_and_choice_pairs"]+=1
        assert set(prediction[q]["gold"])==positives
        checks["matched_relationship_queries"]+=1
    for m in modes:
        sample=ranks[m]
        metric=reported["itt"]["metrics"][m]
        assert [metric[f"hit{h}"] for h in (1,3,5)]==[sum(x<=h for x in sample) for h in (1,3,5)]
        assert abs(metric["mrr300"]-sum(1/x for x in sample)/len(sample))<1e-12
        if m!="rrf":
            for j in range(len(sample)):
                assert (sample[j]<=5)==(ranks["rrf"][j]<=5)
                checks["same_shortlist_hit5"]+=1
    for pair,p in reported["itt"]["comparisons"].items():
        a,b=pair.split("-")
        results=Counter((x==1)-(y==1) for x,y in zip(ranks[a],ranks[b]))
        assert [results[1],results[-1],results[0]]==[p["wins"],p["losses"],p["ties"]]
        checks["paired_effect_sign_counts"]+=1
    checks["token_receipts"]=len(response)
    serial=(json.dumps(dict(checks),indent=2,sort_keys=True)+"\n").encode()
    output=HERE/"audit.json"
    if verify:
        assert output.read_bytes()==serial
    else:
        output.write_bytes(serial)
    print(dict(checks))


if __name__=="__main__":
    audit("--verify" in sys.argv)

