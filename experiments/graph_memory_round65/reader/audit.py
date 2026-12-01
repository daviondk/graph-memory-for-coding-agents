"""Reconcile each reported choice with the frozen candidates, execution batches and target paths."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import statistics

import reader


def digest(b):
    return sha256(b).hexdigest()


def key(*parts):
    return digest("\0".join(parts).encode())


def check():
    here=reader.HERE
    seal=json.loads((here/"seal.json").read_bytes())
    for name in ("hardware.json","answers.jsonl","packs.json"):
        assert digest((here/name).read_bytes())==seal[name.split(".")[0]]
    hw=json.loads((here/"hardware.json").read_bytes())
    assert hw["model_sha256"]==reader.MODEL_SHA and hw["server_sha256"]==reader.SERVER_SHA and "3090" in hw["gpu_during"]
    plan=json.loads((here/"packs.json").read_bytes())
    predictions=[json.loads(line) for line in (here/"answers.jsonl").read_bytes().splitlines()]
    assert len(predictions)==len({a["pack"] for a in predictions})==seal["unique"]
    assert [a["pack"] for a in predictions]==sorted(plan["packs"],key=lambda k:(key("r65-reader-order-v1",plan["packs"][k]["q"],k),k))
    by_key={r["pack"]:r for r in predictions}
    source=reader.read(reader.INPUT/"ranks.json.gz")
    obs=reader.read(reader.INPUT/"observations.json.gz")
    targets=reader.read(reader.OLD/"article-labels.json.gz")["rows"]
    detail=reader.read(here/"per_task.json")
    results=reader.read(here/"results.json")
    arms=("native","fixed_direct","fixed_direct_history","direct","direct_history")
    totals=defaultdict(Counter)
    paired=Counter()
    all_keys=set()
    cells=0
    for q,r in source.items():
        first=r["native_paths"][0]
        goal=set(targets[q])
        ctx=plan["issues"][q]
        assert ctx["first_file"]==first==obs[q]["path"]
        if obs[q]["status"]=="ok":
            assert ctx["excerpt_status"]=="ok" and ctx["excerpt_sha256"]==obs[q]["sha256"]
        for arm in arms:
            order=r["orders"][arm]
            files=[r["native_paths"][j] for j in order]
            files.extend(r["native_paths"][len(order):])
            assert len(files)==len(set(files)) and files[0]==first
            chosen5=sorted(files[1:6],key=lambda p:(key("r65-reader-candidate-v1",q,p),p))
            canon=key("r65-reader-pack-v1",q,*chosen5)
            all_keys.add(canon)
            assert chosen5==ctx["modes"][arm]["paths"] and canon==ctx["modes"][arm]["pack"]
            ans=by_key[canon]
            info=plan["packs"][canon]
            assert ans["prompt_sha256"]==info["token_sha256"] and ans["n_input"]==info["tokens"]
            assert ans["timings"]["prompt_n"]==info["tokens"] and ans["timings"]["cache_n"]==0 and 1<=ans["digit"]<=5
            choice=chosen5[ans["digit"]-1]
            score=(choice in goal)
            assert detail[q]["modes"][arm]["chosen"]==choice and detail[q]["modes"][arm]["hit"]==score
            totals[arm].update(hits=score,oracle_hits=bool(set(chosen5)&goal),mechanical_first=files[1] in goal)
            cells+=1
        g=detail[q]["modes"]["direct_history"]["hit"]
        c=detail[q]["modes"]["direct"]["hit"]
        paired["wins" if g>c else "losses" if g<c else "ties"]+=1
    assert all_keys==set(by_key) and cells==435
    for arm,m in totals.items():
        assert all(m[k]==results["metrics"][arm][k] for k in m)
    assert all(v==results["paired"]["direct_history-direct"]["counts"][k] for k,v in paired.items())
    return dict(model_sha256=reader.MODEL_SHA,server_sha256=reader.SERVER_SHA,
                reconstructed_arm_choices=cells,physical_uncached_prompts=len(all_keys),cohort=len(source),
                official_prefix_digests=sum(v["status"]=="ok" for v in obs.values()),primary=paired,
                scores={k:dict(v) for k,v in totals.items()})


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    facts=check()
    dest=reader.HERE/"audit.json"
    if args.verify:
        assert json.loads(dest.read_bytes())==facts
    else:
        reader.save(dest,facts)
    print(facts["reconstructed_arm_choices"],"decisions independently reconstructed")
