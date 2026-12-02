"""Use the identical alphanumeric analyzer with and without explicit external reference spans."""
import csv
import re
import sys
import polars as pl
from forecast import HERE,DATA,CACHE,bm25,load,save,sha,raw_tokens,graph,Counter


def main(verify):
    with (CACHE/"evaluation_library.csv").open(encoding="utf-8-sig") as src:
        mapping={sha(("r72-source/"+r["trace_key"]).encode())[:20]:r["instance_id"] for r in csv.DictReader(src)}
    frozen=load(HERE/"predictions.json.gz")
    docs=frozen["docids"]
    queries=dict(pl.read_parquet(DATA/"SWEContextBench_Related_Lite.parquet",columns=["instance_id","problem_statement"]).iter_rows())
    source=dict(pl.read_parquet(DATA/"SWEContextBench_Lite_Experience.parquet",columns=["instance_id","problem_statement"]).iter_rows())
    for_masked=[Counter(raw_tokens(graph.MASK.sub(" ",source[mapping[d]]))) for d in docs]
    answer={}
    for q,text in queries.items():
        scores=bm25(raw_tokens(graph.MASK.sub(" ",text)),for_masked)
        order=sorted(range(len(docs)),key=lambda i:(-scores[i],docs[i]))
        answer[q]=dict(order=order,query_spans=len(graph.MASK.findall(text)))
    save("reference-control.json.gz",dict(queries=answer,raw=sha((HERE/"predictions.json.gz").read_bytes()),
              source_documents_with_reference_spans=sum(bool(graph.MASK.search(s)) for s in source.values())),verify)


if __name__=="__main__":
    main("--verify" in sys.argv)
