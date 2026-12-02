"""Freeze retrieval from full official issue statements and completed tool calls. No relevance labels."""
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import polars as pl

HERE=Path(__file__).resolve().parent
EXP=HERE.parents[1]
DATA=Path("D:/CodexResearch/x20-swe-context")
CACHE=Path("D:/CodexResearch/x20-bench-workspace/work/sota_round/swe_context")
sys.path.insert(0,str(EXP/"graph_memory_round71/quality"))
import graph
sys.path.insert(0,str(EXP/"graph_memory_round65/search"))
from project import addresses
from extract import checkout, HF_SHA

ATOM=re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
DIAGNOSTIC=re.compile(r"[A-Za-z_0-9]+")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load(p):
    p=Path(p)
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes())


def save(name,obj,verify):
    p=HERE/name
    data=(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    if verify:
        assert data==(gzip.decompress(p.read_bytes()) if p.suffix==".gz" else p.read_bytes()),p
    else:
        p.write_bytes(gzip.compress(data,mtime=0) if p.suffix==".gz" else data)


def tokens(text):
    found=[]
    for word in ATOM.findall(graph.MASK.sub(" ",text)):
        found.extend(dict.fromkeys(w.lower() for w in [word,*graph.PARTS.findall(word)] if len(w)>=3))
    return found


def raw_tokens(text):
    return [w.lower() for w in DIAGNOSTIC.findall(text) if len(w)>=2]


def tool_memory(raw,stats):
    actions=defaultdict(list)
    replies=defaultdict(list)
    rounds={}
    for step,line in enumerate(raw.splitlines()):
        try:
            obj=json.loads(line)
        except ValueError:
            stats["malformed"]+=1
            continue
        if obj.get("isSidechain"):
            continue
        msg=obj.get("message") or {}
        blocks=msg.get("content")
        if not isinstance(blocks,list):
            continue
        for b in blocks:
            if not isinstance(b,dict):
                continue
            if obj.get("type")=="assistant" and b.get("type")=="tool_use":
                mid=msg.get("id")
                if mid:
                    rounds.setdefault(mid,step)
                actions[b.get("id")].append((step,mid,b.get("name"),b.get("input") or {}))
            if obj.get("type")=="user" and b.get("type")=="tool_result":
                replies[b.get("tool_use_id")].append((step,b.get("is_error"),b.get("content")))
    pos={m:j for j,m in enumerate(rounds)}
    events=[]
    flat=Counter()
    for tid,items in actions.items():
        if not tid or len(items)!=1 or len(replies[tid])!=1:
            continue
        start,mid,kind,args=items[0]
        end,err,contents=replies[tid][0]
        if not mid or err or end<=start:
            continue
        paths=[]
        if kind in ("Glob","Grep"):
            paths=addresses(contents)
            words=graph.terms(str(args.get("pattern") or ""))
        elif kind in ("Read","Edit","MultiEdit"):
            path=checkout(args.get("file_path"))
            words=graph.right(kind,args,graph.text(contents))
            if path and words:
                paths=[path]
        else:
            continue
        if paths:
            flat.update(words)
            events.append((start,end,rounds[mid],pos[mid],kind,paths,words))
            stats["completed_"+kind]+=1
    edges=[[],[]]
    for i,(_,_,round_start,group,kind,paths,words) in enumerate(ordered:=sorted(events,key=lambda e:e[0])):
        if kind in ("Glob","Grep"):
            continue
        for typ in range(1+(kind in ("Edit","MultiEdit"))):
            # The previous source must already have returned when the target action round began.
            eligible=[(end,start,clues) for start,end,_,g,k,seen,clues in ordered[:i]
                      if ((k in ("Glob","Grep")) if typ==0 else k=="Read") and
                      0<group-g<=8 and end<round_start and paths[0] in seen]
            if eligible:
                left=max(eligible,key=lambda v:v[:2])[2]
                edges[typ].append((left,words))
    return flat,edges


def bm25(query,docs):
    df=Counter()
    for d in docs:
        df.update(d.keys())
    n=len(docs)
    mean=sum(d.total() for d in docs)/n
    use=[(w,math.log1p((n-df[w]+.5)/(df[w]+.5))) for w in sorted(set(query)) if w in df]
    return [sum(weight*tf*2.2/(tf+1.2*(.25+.75*d.total()/mean)) for w,weight in use if (tf:=d.get(w)))
            for d in docs] if mean else [0]*n


def rrf(series,weights):
    n=len(series[0])
    total=[0.0]*n
    for values,weight in zip(series,weights):
        order=sorted(range(n),key=lambda d:-values[d])
        i=0
        while i<n and values[order[i]]>0:
            j=i+1
            while j<n and values[order[j]]==values[order[i]]:
                j+=1
            add=weight/(60+(i+1+j)/2)
            for d in order[i:j]:
                total[d]+=add
            i=j
    return total


def strengths(types,weights):
    def best(left,right):
        return max((weights[a]*weights[b] for a in left for b in right if a!=b),default=0)
    found=dict(linked=0,rewired=0,flat=0)
    for pairs in types:
        if not pairs:
            continue
        aa,bb=zip(*pairs)
        for key,rs in (("linked",bb),("rewired",bb[1:]+bb[:1])):
            found[key]=max([found[key]]+[best(a,b) for a,b in zip(aa,rs)])
        found["flat"]=max(found["flat"],best(set().union(*aa),set().union(*bb)))
    return found


def full_orders(docids,fields,head_graph,enabled):
    def ranked(values):
        return sorted(range(len(docids)),key=lambda i:(-values[i],docids[i]))
    x,cl,ac,unfiltered=fields
    s=rrf((x,cl,ac),(2,1,1))
    b=ranked(s)
    h,i=b[:2]
    options=dict(issue=ranked(x),issue_with_references=ranked(unfiltered),issue_closure=ranked(rrf((x,cl),(2,1))),
                 rrf=b,closure=ranked(cl),actions=ranked(ac))
    eligible=s[h]>0 and s[i]>=.97*s[h]
    for key in ("linked","rewired","flat","linked_no_margin"):
        signal="linked" if key=="linked_no_margin" else key
        flip=enabled and (eligible or key=="linked_no_margin" and s[i]>0) and head_graph[1][signal]>head_graph[0][signal]
        options[key]=[i,h]+b[2:] if flip else b
    return options,eligible


def main(verify):
    inputs=[DATA/"SWEContextBench_Related_Lite.parquet",DATA/"SWEContextBench_Lite_Experience.parquet",
            CACHE/"evaluation_library.csv",CACHE/"cards.json",EXP/"graph_memory_round64/trace_read/sequences.json.gz",
            EXP/"graph_memory_round70/benchmark/overlaps.json.gz"]
    public=load(EXP/"graph_memory_round60/benchmark/source.json")["official_tables"]
    assert sha(inputs[0].read_bytes())==public[inputs[0].name] and sha(inputs[1].read_bytes())==HF_SHA
    # These are the only parquet columns accessible to the forecast.
    queries=dict(pl.read_parquet(inputs[0],columns=["instance_id","problem_statement"]).iter_rows())
    issue=dict(pl.read_parquet(inputs[1],columns=["instance_id","problem_statement"]).iter_rows())
    mapping={r["trace_key"]:r["instance_id"] for r in csv.DictReader(inputs[2].open(encoding="utf-8-sig"))}
    old={r["key"]:r["closure"] for r in load(inputs[3])}
    allowed_sources={r["session"]:r for r in load(inputs[4])}
    allowed_queries={r["target"]:r["allowed"] for r in load(inputs[5])}
    keys=sorted(mapping,key=lambda s:sha(("r72-source/"+s).encode()))
    docids=[sha(("r72-source/"+s).encode())[:20] for s in keys]
    assert len(set(docids))==len(issue)==len(keys)==300 and len(queries)==99
    assert set(issue)==set(mapping.values())
    stat=Counter()
    action_docs=[]
    all_edges=[]
    pins={}
    doc_stats=[]
    for key in keys:
        row=allowed_sources[sha(("trace-v1/"+key).encode())[:16]]
        if row.get("excluded"):
            flat,edges=Counter(),[[],[]]
            stat["sources_excluded"]+=1
        else:
            raw=(DATA/"traces"/(key+".jsonl")).read_bytes()
            pins[key]=sha(raw)
            assert pins[key]==row["sha256"]
            flat,edges=tool_memory(raw,stat)
        a,b=map(len,edges)
        stat.update(dict(has_actions=bool(flat),has_edges=bool(a+b),search_edges=a,read_edges=b,
                         has_search_edges=bool(a),has_read_edges=bool(b)))
        action_docs.append(flat)
        all_edges.append(edges)
        doc_stats.append([a,b])
    fields=[[Counter(tokens(issue[mapping[s]])) for s in keys],[Counter(tokens(old[s])) for s in keys],
            action_docs,[Counter(raw_tokens(issue[mapping[s]])) for s in keys]]
    union=Counter()
    for i in range(300):
        union.update(set(fields[0][i])|set(fields[1][i])|set(fields[2][i]))
    projection={}
    answers={}
    for q,text in sorted(queries.items()):
        cleaned=tokens(text)
        vocab=sorted({w for w in cleaned if 1<=union[w]<=30})
        number={w:i for i,w in enumerate(vocab)}
        weight=[math.log1p((300-union[w]+.5)/(union[w]+.5)) for w in vocab]
        lexical=[bm25(cleaned if i<3 else raw_tokens(text),d) for i,d in enumerate(fields)]
        native=rrf(lexical[:3],(2,1,1))
        pair=sorted(range(300),key=lambda i:(-native[i],docids[i]))[:2]
        sketch=[]
        graphs=[]
        for doc in pair:
            groups=[[[sorted(number[w] for w in a if w in number),sorted(number[w] for w in b if w in number)]
                     for a,b in pairs] for pairs in all_edges[doc]]
            sketch.append(groups)
            graphs.append(strengths(groups,weight))
        ranks,near=full_orders(docids,lexical,graphs,allowed_queries[q])
        answers[q]={name:[docids[i] for i in order] for name,order in ranks.items()}
        projection[q]=dict(fields=lexical,eligible=near,allowed=allowed_queries[q],head=pair,edges=sketch,weights=weight,
                           graph_scores=graphs,raw_query_sha256=sha(text.encode()))
    save("projection.json.gz",dict(docids=docids,doc_edges=doc_stats,queries=projection),verify)
    # Index-coded permutations prevent duplicating long hexadecimal strings in each order.
    pos={d:i for i,d in enumerate(docids)}
    save("predictions.json.gz",dict(docids=docids,queries={q:{k:[pos[d] for d in v] for k,v in arms.items()}
                                                       for q,arms in answers.items()}),verify)
    save("source.json",dict(stats=dict(stat),sources={p.name:sha(p.read_bytes()) for p in inputs},trace_sha256=pins,
                            document_key_scheme="sha256('r72-source/'+trace_key)[:20]"),verify)
    save("seal.json",{name:sha((HERE/name).read_bytes()) for name in
                     ("PROTOCOL_RU.md","forecast.py","source.json","projection.json.gz","predictions.json.gz")},verify)
    print(dict(stat))


if __name__=="__main__":
    main("--verify" in sys.argv)
