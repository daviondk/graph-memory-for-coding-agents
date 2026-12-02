"""Independent replay of all packet hashes from outcome-free source observations and official query bytes."""
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
import math
from pathlib import PurePosixPath
import sys
import polars as pl
from packs import CACHE, DATA, HERE, RETR, SYSTEM, graph


def h(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean(s):
    return " ".join(graph.MASK.sub(" ",s).split())


def inventory(raw):
    stream=[]
    for step,record in enumerate(raw.splitlines()):
        try:
            row=json.loads(record)
        except ValueError:
            continue
        if row.get("isSidechain"):
            continue
        items=(row.get("message") or {}).get("content")
        if not isinstance(items,list):
            continue
        stream.extend((step,row.get("type"),child) for child in items if isinstance(child,dict))
    calls=Counter(x.get("id") for _,r,x in stream if r=="assistant" and x.get("type")=="tool_use")
    observed={}
    successes=Counter()
    for i,r,item in stream:
        if r=="user" and item.get("type")=="tool_result":
            tid=item.get("tool_use_id")
            observed[tid]=(i,item)
            successes[tid]+=1
    actions=[]
    for i,r,item in stream:
        if r!="assistant" or item.get("type")!="tool_use" or item.get("name") not in {"Read","Edit","MultiEdit"}:
            continue
        tid=item.get("id")
        if not tid or calls[tid]!=1 or successes[tid]!=1:
            continue
        j,answer=observed[tid]
        if i>=j or answer.get("is_error"):
            continue
        inp=item.get("input") or {}
        absolute=inp.get("file_path")
        if not isinstance(absolute,str):
            continue
        parts=PurePosixPath(absolute.replace(chr(92),"/")).parts
        if "testbed" not in parts or ".." in parts:
            continue
        path="/".join(parts[parts.index("testbed")+1:])
        if not path:
            continue
        edit=item["name"]!="Read"
        if edit:
            parts=[e for e in inp.get("edits",[inp]) if isinstance(e,dict) and isinstance(e.get("new_string"),str)
                   and isinstance(e.get("old_string"),str) and e["new_string"]!=e["old_string"]]
            if not parts:
                continue
            excerpt="\n".join(s for e in parts for s in (e["old_string"],e["new_string"]))[:4096]
        else:
            body=answer.get("content")
            if isinstance(body,list):
                body="\n".join(x.get("text","") for x in body if isinstance(x,dict) and x.get("type")=="text")
            if not isinstance(body,str) or not graph.NUMBERED.search(body):
                continue
            excerpt=graph.NUMBERED.sub("",body[:4096])
        names=list(dict.fromkeys(graph.DEFS.findall(excerpt)))
        words=graph.terms(" ".join([path,*names]))
        if not words:
            continue
        readable=("Edited " if edit else "Read ")+path
        if names:
            readable+="; definitions "+", ".join(names)
        actions.append(dict(end=j,edit=edit,words=words,description=clean(readable)))
    return actions


def main(verify):
    with gzip.open(HERE/"packs.json.gz", "rt", encoding="utf-8") as f:
        plan=json.load(f)
    src=json.loads((RETR/"source.json").read_bytes())["trace_sha256"]
    issue=dict(pl.read_parquet(DATA/"SWEContextBench_Lite_Experience.parquet",columns=["instance_id","problem_statement"]).iter_rows())
    queries=dict(pl.read_parquet(DATA/"SWEContextBench_Related_Lite.parquet",columns=["instance_id","problem_statement"]).iter_rows())
    closure={r["key"]:r["closure"] for r in json.loads((CACHE/"cards.json").read_bytes())}
    docs={}
    counts=Counter()
    with (CACHE/"evaluation_library.csv").open(encoding="utf-8-sig") as f:
        for record in csv.DictReader(f):
            key=record["trace_key"]
            if key in src:
                raw=(DATA/"traces"/(key+".jsonl")).read_bytes()
                assert hashlib.sha256(raw).hexdigest()==src[key]
                events=inventory(raw)
                a,b=clean(issue[record["instance_id"]]),clean(closure[key])
                counts.update(set().union(*(e["words"] for e in events)))
            else:
                events=[]
                a,b="Withheld.",""
            docs[h("r72-source/"+key)[:20]]=(a,b,events)
    stats=Counter()
    for q, record in plan["queries"].items():
        query=queries[q]
        assert h(query)==record["query_sha"]
        if not record["allowed"]:
            continue
        qt=graph.terms(query)
        heads={m:["New issue:\n"+query+"\n\nPrior sessions:\n"] for m in record["packs"]}
        for k,doc in enumerate(record["slots"]):
            a,b,options=docs[doc]
            extra=" ".join(x for x in (b[500:].strip(),a[500:].strip()) if x)[:160]
            assert len(extra)==record["extra_char_budget"][k]
            selected=recent=None
            if options:
                latest_first=sorted(options,key=lambda e:(e["edit"],e["end"]),reverse=True)
                def score(e):
                    return sum(math.log(301/(counts[t]+.5)) for t in sorted(qt&e["words"]) if 1<=counts[t]<=30)
                best=max(score(e) for e in latest_first)
                recent=latest_first[0]
                selected=next(e for e in latest_first if score(e)==best)
                stats["slot_with_eligible_action"]+=1
                if best>0:
                    stats["slot_with_rare_shared_term"]+=1
                    shared={t for t in (qt&selected["words"]) if 1<=counts[t]<=30}
                    visible=graph.terms(selected["description"][:len(extra)])
                    if shared&visible:
                        stats["slot_preserves_a_shared_term_in_visible_note"]+=1
                    else:
                        stats["slot_loses_all_shared_terms_after_truncation"]+=1
                if selected["end"]!=recent["end"]:
                    stats["slot_changed_source_action"]+=1
                if len(selected["description"])>len(extra):
                    stats["slot_truncates_selected_action"]+=1
            assert [(e["end"] if e else None) for e in [recent,selected]]==record["action_ends"][k]
            for m,act in (("text",None),("recent",recent),("selected",selected)):
                context=extra if act is None else (act["description"]+" | "+extra)[:len(extra)]
                row=f"Card {k+1}\nEarlier issue: {a[:500]}\nConclusion: {b[:500]}\nAdditional context: {context}"
                heads[m].append(("\n\n" if k else "")+row)
                stats["source_cards"]+=1
        for mode,body in heads.items():
            text="".join(body)+"\n\nChoose one digit."
            pk=record["packs"][mode]
            assert pk==h(SYSTEM+"\0"+text) and h(text)==plan["packs"][pk]["user_sha"] and len(text)==plan["packs"][pk]["chars"]
            stats["packet_roles"]+=1
    stats["indexed_source_records"]=sum(len(e) for _,_,e in docs.values())
    stats["historical_sessions_with_actions"]=sum(bool(e) for _,_,e in docs.values())
    stats["historical_sessions"]=len(docs)
    stats["hashed_raw_traces"]=len(src)
    stats["unique_packets"]=len(plan["packs"])
    encoded=(json.dumps(dict(stats),sort_keys=True,indent=2)+"\n").encode()
    file=HERE/"input-audit.json"
    if verify:
        assert file.read_bytes()==encoded
    else:
        file.write_bytes(encoded)
    print(dict(stats))


if __name__=="__main__":
    main("--verify" in sys.argv)

