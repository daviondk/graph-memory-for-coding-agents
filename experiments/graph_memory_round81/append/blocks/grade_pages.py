"""Verify every sealed answer and summarize transferred bytes and page requests."""
import argparse
from collections import defaultdict
from random import Random
from statistics import mean

from pages import HERE, bucket, decode_page, encode
from predict import fetch, save, totals, transitions
from grade import truth
from study import quantile


def verify_answers():
    pred=fetch(HERE/"predictions.json.gz")
    for uid,run,task,saved,omitted,headers,next_event in transitions():
        row=pred[uid]
        expected=truth([*saved,*omitted,next_event])
        all_values=totals(sorted([*saved,*omitted,next_event]))
        visible=totals([*saved,next_event])
        header,pages=encode(totals(omitted))
        assert len(header)==row["header"]
        for plan,output in row["arms"].items():
            assert set(output["top"])==set(expected)
            ids=output["pages"]
            assert len(ids)==len(set(ids)) and output["bytes"]==sum(len(pages[i]) for i in ids)
            for block in ids:
                contents=decode_page(pages[block])
                for path,key in all_values.items():
                    if bucket(path)==block:
                        sv,st=visible.get(path,(0,(-1,0)))
                        rv,rt=contents.get(path,(0,(-1,0)))
                        assert (sv+rv,max(st,rt))==key
    return pred


def summarize(rows):
    results={}
    for run in ("3","4"):
        batch=[r for r in rows.values() if r["run"]==run]
        blocks=defaultdict(list)
        for r in batch:
            costs=r["arms"]
            blocks[r["task"]].append(costs["Threat"]["bytes"]-costs["StaticMax"]["bytes"])
        ds=[mean(v) for _,v in sorted(blocks.items())]
        rng=Random(811615)
        bs=sorted(sum(rng.choices(ds,k=len(ds)))/len(ds) for _ in range(10000))
        methods={}
        for m in ("Threat","StaticMax","Sequential","All"):
            methods[m]=dict(payload=sum(r["arms"][m]["bytes"] for r in batch),
                            reads=sum(len(r["arms"][m]["pages"]) for r in batch),
                            any=sum(bool(r["arms"][m]["pages"]) for r in batch))
        results[run]=dict(n=len(batch), tasks=len(ds), headers=sum(r["header"] for r in batch),
                          methods=methods,delta=mean(ds),ci=[quantile(bs,.025),quantile(bs,.975)],
                          fewer_tasks=sum(x<0 for x in ds),more_tasks=sum(x>0 for x in ds))
    return results


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=summarize(verify_answers())
    save("blocks/results.json",result,args.verify)
    print(result)
