"""Audit projection, BM25 ranks, reciprocal-rank ties, original and permuted local edge features."""
from collections import Counter
import csv
import math
import sys
import polars as pl
from forecast import HERE,DATA,CACHE,load,save,sha,tokens,raw_tokens,graph,tool_memory


def independent_bm25(texts,queries):
    count=len(texts)
    postings={}
    lengths=[]
    for i,words in enumerate(texts):
        counts=Counter(words)
        lengths.append(sum(counts.values()))
        for w,freq in counts.items():
            postings.setdefault(w,[]).append((i,freq))
    avg=sum(lengths)/count
    result={}
    for q,query in queries.items():
        scores=[0.0]*count
        for w in sorted(set(query)):
            hits=postings.get(w,[])
            df=len(hits)
            idf=math.log((count+1)/(df+.5))
            for idx,freq in hits:
                de=freq+1.2*(.25+.75*lengths[idx]/avg)
                scores[idx]+=idf*(freq*2.2/de)
        result[q]=scores
    return result


def verify(verify_only):
    src=load(HERE/"source.json")
    bank=load(HERE/"projection.json.gz")
    frozen=load(HERE/"predictions.json.gz")["queries"]
    control=load(HERE/"reference-control.json.gz")
    graded=load(HERE/"per-target.json.gz")
    out=load(HERE/"results.json")
    docs=bank["docids"]
    history_text=dict(pl.read_parquet(DATA/"SWEContextBench_Lite_Experience.parquet",columns=["instance_id","problem_statement"]).iter_rows())
    query=dict(pl.read_parquet(DATA/"SWEContextBench_Related_Lite.parquet",columns=["instance_id","problem_statement"]).iter_rows())
    raw_ids={}; official_to_short={}
    with (CACHE/"evaluation_library.csv").open(encoding="utf-8-sig") as srcfile:
        for r in csv.DictReader(srcfile):
            idx=docs.index(sha(("r72-source/"+r["trace_key"]).encode())[:20])
            official_to_short[r["instance_id"]]=idx
            raw_ids[idx]=(r["instance_id"],r["trace_key"])
    card={v["key"]:v["closure"] for v in load(CACHE/"cards.json")}
    fields=[[],[],[],[],[]]
    all_edges=[]
    for i in range(len(docs)):
        oid,sid=raw_ids[i]
        fields[0].append(tokens(history_text[oid]))
        fields[1].append(tokens(card[sid]))
        if sid in src["trace_sha256"]:
            raw=(DATA/"traces"/(sid+".jsonl")).read_bytes()
            assert sha(raw)==src["trace_sha256"][sid]
            counts,edges=tool_memory(raw,Counter())
        else:
            counts,edges={},[[],[]]
        assert [len(z) for z in edges]==bank["doc_edges"][i]
        all_edges.append(edges)
        fields[2].append((Counter(counts)).elements())
        fields[3].append(raw_tokens(history_text[oid]))
        fields[4].append(raw_tokens(graph.MASK.sub(" ",history_text[oid])))
    fields[2]=[list(row) for row in fields[2]]
    qtokens={q:tokens(t) for q,t in query.items()}
    field_score=[independent_bm25(field,qtokens if f<3 else {q:raw_tokens(t if f==3 else graph.MASK.sub(" ",t))
                                                        for q,t in query.items()}) for f,field in enumerate(fields)]
    docfreq=Counter()
    for i in range(300):
        docfreq.update(set(fields[0][i])|set(fields[1][i])|set(fields[2][i]))
    relations={}
    for q,s in pl.read_parquet(DATA/"SWEContextBench_Relationship.parquet",columns=["related_instance_id","experience_instance_id"]).iter_rows():
        if s in official_to_short:
            relations.setdefault(q,set()).add(official_to_short[s])
    results=Counter()
    for q,z in bank["queries"].items():
        truth=relations[q]
        assert z["raw_query_sha256"]==sha(query[q].encode()) and sorted(truth)==graded[q]["positive"]
        payload=z["fields"]
        for f,arr in enumerate(payload):
            assert all(math.isclose(x,y,rel_tol=1e-12,abs_tol=1e-12) for x,y in zip(arr,field_score[f][q]))
            results["independent_bm25_cells"]+=len(arr)
        puremask=sorted(range(300),key=lambda d:(-field_score[4][q][d],docs[d]))
        # Ties lost to roundoff in recomputing equivalent arithmetic are compared under exact stored rank below.
        original=control["queries"][q]["order"]
        assert all(math.isclose(field_score[4][q][x],field_score[4][q][y],rel_tol=1e-12,abs_tol=1e-12)
                   for x,y in zip(puremask,original) if x!=y)
        transforms=[]
        for arr in payload[:3]:
            proportions=[0 if x<=0 else 1/(60.5+sum(y>x for y in arr)+sum(y==x for y in arr)/2) for x in arr]
            transforms.append(proportions)
        scores=[sum((2*transforms[0][d],transforms[1][d],transforms[2][d])) for d in range(300)]
        native=sorted(range(300),key=lambda d:(-scores[d],docs[d]))
        assert native==frozen[q]["rrf"]
        near=scores[native[1]]>0 and scores[native[1]]>=.97*scores[native[0]]
        assert near==z["eligible"]
        vocab=sorted({w for w in qtokens[q] if 1<=docfreq[w]<=30})
        idf={w:math.log((301)/(docfreq[w]+.5)) for w in vocab}
        vs=[]
        for idx in native[:2]:
            evidence={k:set() for k in ("linked","rewired","flat")}
            for group in all_edges[idx]:
                m=len(group)
                for j,(aa,_) in enumerate(group):
                    left=set(vocab)&aa
                    for l,(_,bb) in enumerate(group):
                        hits={(a,b) for a in left for b in set(vocab)&bb if a!=b}
                        evidence["flat"]|=hits
                        if l==j:
                            evidence["linked"]|=hits
                        if l==(j+1)%m:
                            evidence["rewired"]|=hits
            vs.append({k:max((idf[a]*idf[b] for a,b in v),default=0) for k,v in evidence.items()})
        for a,b in zip(vs,z["graph_scores"]):
            assert all(math.isclose(a[k],b[k],rel_tol=1e-12) for k in a)
        for arm in ("linked","rewired","flat","linked_no_margin"):
            k="linked" if arm=="linked_no_margin" else arm
            # Use subset counts derived from raw receipts. All equal IDF products therefore remain equal.
            superior=vs[1][k]>vs[0][k] and not math.isclose(vs[1][k],vs[0][k],rel_tol=1e-12)
            swap=superior and z["allowed"] and (near or arm=="linked_no_margin" and scores[native[1]]>0)
            expected=[native[1],native[0],*native[2:]] if swap else native
            assert expected==frozen[q][arm]
            results["graph_orders"]+=1
        for key,order in {**frozen[q],"matching_masked_reference_control":original}.items():
            rank=next(i for i,d in enumerate(order,1) if d in truth)
            assert rank==graded[q]["arms"][key]
            results["source_label_rank_pairs"]+=1
        results["queries"]+=1
    assert results["queries"]==out["n"]
    save("audit.json",dict(results),verify_only)
    print(dict(results))


if __name__=="__main__":
    verify("--verify" in sys.argv)
