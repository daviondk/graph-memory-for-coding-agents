"""Verify the frozen five choices and independently count anchored historical witnesses, without repair labels."""
import argparse
import base64
import gzip
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
PRIOR=EXP/"graph_memory_round65/reader"
sys.path.insert(0,str(PRIOR))
import reader as previous
CACHE=Path("D:/CodexResearch/x20-r66-reader-evidence")
ARMS=("real","permuted","masked")


def packed(x):
    return gzip.compress(json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode(),mtime=0)


def load(p):
    data=Path(p).read_bytes()
    return json.loads(gzip.decompress(data) if Path(p).suffix==".gz" else data)


def cards():
    old,obs,registry=previous.sealed_inputs()
    p=load(PRIOR/"packs.json");s=load(PRIOR/"seal.json")
    assert previous.digest((PRIOR/"packs.json").read_bytes())==s["packs"]
    assert p["params"]==previous.PARAMS and p["model"]==previous.MODEL_SHA and p["server"]==previous.SERVER_SHA
    source_path=previous.OLD/"article-source.json.gz"
    digest=previous.digest(source_path.read_bytes())
    assert digest==load(previous.INPUT/"seal.json")["digest"][source_path.relative_to(EXP).as_posix()]
    src=load(source_path)["rows"]
    output={}
    for q,r in sorted(old.items()):
        prior=p["issues"][q]
        ar=prior["modes"]["direct_history"]
        assert ar==previous.choices(q,r)["direct_history"]
        imp=list(obs[q]["imports"]);first=prior["first_file"]
        assert (r["base"],obs[q]["path"],imp)==(src[q]["base"],first,r["imports"])
        assert obs[q]["base"]==r["base"] and r["native_paths"][0]==first
        assert prior["excerpt_status"]==obs[q]["status"]
        assert prior["issue_sha256"]==registry["selected"][q]["description_sha256"]
        assert len(ar["paths"])==len(set(ar["paths"]))==5
        choices=ar["paths"]
        data=src[q]
        # Independent reconstruction from the pre-task history. Per anchor, cap after eight eligible events.
        per={a:[(sha,paths) for sha,size,paths in data["past"] if 2<=size<=20 and a in paths][:8] for a in imp}
        assert {a:[h for h,_ in evs] for a,evs in per.items()}==r["slots"]
        rows=[]
        for path in choices:
            direct=path in imp
            events=[(a,h) for a,evs in per.items() for h,paths in evs if path in paths and not direct and path!=first]
            assert len(events)==r["support"].get(path,0)
            fields=[int(direct),len(events)] if obs[q]["status"]=="ok" else ["?","?"]
            rows.append(dict(path=path,fields=fields,witnesses=events))
        output[q]=dict(project=prior["project"],base=r["base"],first=first,paths=choices,prior_pack=ar["pack"],issue_sha256=prior["issue_sha256"],
                       excerpt_sha256=prior["excerpt_sha256"],excerpt_status=prior["excerpt_status"],fields=[x["fields"] for x in rows],
                       witnesses=[x["witnesses"] for x in rows],direct_imports=imp)
    return output,obs,registry


def collect_contexts(cs,obs,registry):
    CACHE.mkdir(parents=True,exist_ok=True)
    file=CACHE/"contexts.json.gz"
    if file.exists():
        known=load(file)
    else:
        text=previous.official_issues(registry,cs)
        with ThreadPoolExecutor(5) as pool:
            excerpts=dict(pool.map(previous.load_excerpt,sorted(obs.items())))
        known={q:dict(issue=text[q],excerpt=base64.b64encode(excerpts[q][0]).decode(),status=excerpts[q][1]) for q in cs}
    for q,r in cs.items():
        raw=base64.b64decode(known[q]["excerpt"],validate=True)
        assert previous.digest(known[q]["issue"])==r["issue_sha256"]
        assert (previous.digest(raw) if raw else None)==r["excerpt_sha256"]
        assert known[q]["status"]==r["excerpt_status"]
    if not file.exists():
        file.write_bytes(packed(known))
    return file


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--collect",action="store_true")
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    records,obs,registry=cards()
    dst=HERE/"cards.json.gz"
    payload=packed(records)
    if args.verify:
        assert dst.read_bytes()==payload
    else:
        dst.write_bytes(payload)
    if args.collect:
        file=collect_contexts(records,obs,registry)
        print("Private on D: 87 verified issue bodies/excerpts,",file.stat().st_size,"compressed bytes")
    print("Cases",len(records),"rows",sum(len(c["paths"]) for c in records.values()),
          "different candidate labels",sum(len(set(map(tuple,c["fields"])))>1 for c in records.values()))


if __name__=="__main__":
    main()
