"""Score original and expanded lists. --official also rechecks every metric with the authors' code."""
import gzip
import json
from pathlib import Path
import sys
import numpy as np
from forecast import HERE, archive, get_rows

ARMS=("base","graph","pop","directory","always")
DOC_EXT=set(".md .markdown .mdown .mkd .mdx .txt .text .rst .adoc .asciidoc".split())


def measure(order,truth):
    doc=lambda p:Path(p.strip().lower()).suffix in DOC_EXT
    if any(not doc(p) for p in truth):
        order=[p for p in order if not doc(p)]
        truth=[p for p in truth if not doc(p)]
    targets=set(truth)
    proposed=set(order)
    tp=len(targets&proposed)
    return dict(hit=int(tp>0),correct_paths=tp,slots=len(proposed),
                f1=2*tp/(len(targets)+len(proposed)) if targets or proposed else 0,
                recall=tp/len(targets) if targets else 0)


def evaluate(reference):
    data=json.loads(gzip.decompress((HERE/"predictions.json.gz").read_bytes()))
    gold={r["id"]:r["gold"] for r in get_rows(HERE.parent/"transfer/file_labels.jsonl.gz")}
    rows=[]
    for r in data:
        if r["id"] not in gold:continue
        row=dict(id=r["id"],repo=r["repo"],panel=r["panel"],choices={})
        for arm in ARMS:
            extra=r["extra"].get(arm)
            order=r["base"]+([extra] if extra else [])
            assert len(order)==len(set(order))<=3
            truth=gold[r["id"]]
            metrics=measure(order,truth)
            if reference:
                p,g=reference.prepare_files_for_scoring(order,truth,ignore_md_changes=True)
                scores=reference.file_scores(p,g)
                assert abs(metrics["f1"]-scores["f1"])<1e-12
                assert metrics["hit"]==reference.hit_at_k(p,g,3)
                assert abs(metrics["recall"]-reference.gold_file_recall_at_k(p,g,3))<1e-12
            row["choices"][arm]=dict(metrics,added=int(extra is not None))
        rows.append(row)
    summary={}
    for name in ("disjoint","overlap"):
        panel=[r for r in rows if r["panel"]==name]
        repos=sorted(set(r["repo"] for r in panel))
        groups=np.array([repos.index(r["repo"]) for r in panel])
        draws=np.random.default_rng(76047).integers(len(repos),size=(10000,len(repos)))
        size=np.bincount(groups)[draws].sum(axis=1)
        result={}
        for arm in ARMS:
            pairs=[(r["choices"][arm],r["choices"]["base"]) for r in panel]
            diff=np.array([a["f1"]-b["f1"] for a,b in pairs])
            grouped=np.bincount(groups,weights=diff,minlength=len(repos))
            extras=sum(a["added"] for a,_ in pairs)
            new=sum(a["correct_paths"]-b["correct_paths"] for a,b in pairs)
            assert all(a["hit"]>=b["hit"] for a,b in pairs)
            result[arm]=dict(hit=sum(a["hit"] for a,_ in pairs),added=extras,added_gold=new,
                             extra_without_new_gold=extras-new,new_hits=sum(a["hit"]-b["hit"] for a,b in pairs),
                             resolved_slots=sum(a["slots"] for a,_ in pairs),
                             recall=float(np.mean([a["recall"] for a,_ in pairs])),
                             file_f1=float(np.mean([a["f1"] for a,_ in pairs])),delta_f1=float(diff.mean()),
                             wins=int((diff>0).sum()),losses=int((diff<0).sum()),
                             ci95_f1=np.quantile(grouped[draws].sum(axis=1)/size,[.025,.975]).tolist())
        summary[name]=dict(n=len(panel),repos=len(repos),arms=result)
    return rows,summary


if __name__=="__main__":
    ref=None
    if "--official" in sys.argv:
        import ast
        from hashlib import sha256
        from types import SimpleNamespace
        from urllib.request import urlopen
        from predict import ISS
        with urlopen(ISS+"localization_bench/localization_eval/metrics.py",timeout=30) as reply:
            source=reply.read()
        assert sha256(source).hexdigest()=="76d4d15fe94038e2a90da247054594aa04b10e6c09440e51be182a27e0b8f21d"
        wanted={"prepare_files_for_scoring","is_md_like_path","hit_at_k","gold_file_recall_at_k","file_scores"}
        functions=[n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name in wanted]
        constants=[n for n in ast.parse(source).body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=="MD_LIKE_EXTENSIONS"]
        assert len(functions)==len(wanted) and len(constants)==1
        env={"Path":Path}
        exec(compile(ast.Module(body=constants+functions,type_ignores=[]),"official_metrics","exec"),env)
        ref=SimpleNamespace(**{name:env[name] for name in wanted})
    rows,res=evaluate(ref)
    verify="--verify" in sys.argv
    archive(HERE/"per-task.json.gz",rows,verify)
    raw=(json.dumps(res,sort_keys=True,indent=2)+"\n").encode()
    if verify: assert (HERE/"results.json").read_bytes()==raw
    else:(HERE/"results.json").write_bytes(raw)
    for k,item in res.items():
        print(k,item["n"],{a:(v["added"],v["added_gold"],v["new_hits"],round(v["file_f1"],6),v["wins"],v["losses"]) for a,v in item["arms"].items()})
