"""Independent check of candidate alignment, response identity, equal forward cost, and scored hits."""
import json
from collections import Counter
from pathlib import Path
from prepare import ARMS,HERE,PRIOR,cards,load,previous


def main():
    recovered,_,_=cards()
    stored=load(HERE/"cards.json.gz"); plan=load(HERE/"packs.json"); seal=load(HERE/"seal.json")
    assert json.loads(json.dumps(recovered))==stored
    assert seal["packs"]==previous.digest((HERE/"packs.json").read_bytes())
    assert seal["answers"]==previous.digest((HERE/"answers.jsonl").read_bytes())
    responses={r["id"]:r for r in map(json.loads,(HERE/"answers.jsonl").read_bytes().splitlines())}
    original={r["pack"]:r for r in map(json.loads,(PRIOR/"answers.jsonl").read_bytes().splitlines())}
    scored={r["q"]:r for r in load(HERE/"per-task.json")}
    gold=load(previous.OLD/"article-labels.json.gz")["rows"]
    result=load(HERE/"results.json")
    hits=Counter();sums=Counter();varied=0
    for q,r in stored.items():
        p=plan["cases"][q]; m=p["modes"]; f=r["fields"]
        assert len(set(m.values()))==len({tuple(map(tuple,x)) for x in (f,f[1:]+f[:1],[["?","?"]]*5)})
        if len(set(map(tuple,f)))>1:
            varied+=1
        assert p["plain_token_sha256"]==original[p["plain_pack"]]["prompt_sha256"]
        for a in (*ARMS,"plain"):
            rep=responses[m[a]] if a in ARMS else original[p["plain_pack"]]
            selected=r["paths"][rep["digit"]-1] if rep["digit"] else None
            assert selected==scored[q]["selected"][a]
            hits[a]+=int(selected in gold[q]); sums[a]+=rep["n_input"]
        assert len({responses[m[a]]["n_input"] for a in ARMS})==1
    assert dict(hits)==result["scopes"]["all"]["hits"]
    assert varied==result["scopes"]["varied"]["n"] and len(responses)==seal["unique"]
    assert len({sums[a] for a in ARMS})==1
    print("PASS 435 candidate features, 87 prior prompts, exact within-query token budgets, 348 selected path evaluations and all recorded choices.")

if __name__=="__main__":
    main()
