"""Use unaltered published tails and official ARB score functions to evaluate sealed projections."""
import argparse
import ast
from hashlib import sha256
import importlib.util
from statistics import mean
from forecast import HERE,DISPATCH,ADMISSION,EXP
from policy import MODES
from rank import read,write

def release_api():
    spec=importlib.util.spec_from_file_location("admission_evaluation",ADMISSION/"grade.py")
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod

def main(verify):
    rel=release_api();src=(rel.CODECACHE/"baseline.py").read_bytes()
    assert sha256(src).hexdigest()=="5a82f9a087eb90f9ada2ad6b6047fe8b9781b013749f3d176b1cbdbe7b7f05d1"
    funcs=[n for n in ast.parse(src).body if isinstance(n,ast.FunctionDef) and n.name in ("reciprocal_rank","recall_at")]
    f={};exec(compile(ast.Module(funcs,type_ignores=[]),"official","exec"),f)
    canon=read(EXP/"graph_memory_round63/codenib/source_audit/canonical.json.gz")
    freeze=read(HERE/"seal.json");tables={};outrows={}
    for tag in rel.RELEASES:
        path=HERE/(tag+"-ranks.json.gz")
        assert freeze["sha256"][path.relative_to(EXP).as_posix()]==sha256(path.read_bytes()).hexdigest()
        pred=read(path);rows={};checks=0
        truth=read(DISPATCH/(tag+"-truth.json.gz")) if tag.startswith("base") else None
        for obs in rel.original(tag):
            q=obs["sample_id"];full=obs["ranked_files"];gold=set(canon[q]["gold_files"])
            assert (obs["repo"],obs["base_commit"])==(canon[q]["repo"],canon[q]["base"])
            if truth is None:
                assert set(obs["gold_files"])==gold
            r=pred[q];policies={"full":r["full_orders"]}
            for k,methods in r["cutoffs"].items():
                for m,solution in methods.items():
                    policies[k+"/"+m]=solution["orders"]
            scores={}
            cache={}
            for name,orders in policies.items():
                scores[name]={}
                for arm,ix in orders.items():
                    key=tuple(ix)
                    if key not in cache:
                        files=[full[i] for i in ix]+full[20:]
                        val={f"Recall@{k}":f["recall_at"](gold,files,k) for k in (5,10,20)}
                        val.update({"Hit@5":int(bool(gold.intersection(files[:5]))),"MRR":f["reciprocal_rank"](gold,files)})
                        assert val==rel.score(files,gold)
                        cache[key]=val
                    scores[name][arm]=cache[key]
            reference=obs["metrics"] if truth is None else truth[q]["official"]
            native=scores["full"]["native"]
            for k in native:
                if k in reference:
                    assert abs(native[k]-reference[k])<=1e-6
                    checks+=1
            for depth in ("5","10"):
                guarantee=["Hit@5","Recall@5"]+(["Recall@10"] if depth=="10" else [])
                for arm in MODES:
                    for m in guarantee:
                        assert scores[depth+"/all_controls"][arm][m]==scores["full"][arm][m]
            rows[q]=dict(repo=obs["repo"],scores=scores)
        assert len(rows)==len(pred)==345
        averages={p:{a:{k:mean(r["scores"][p][a][k] for r in rows.values()) for k in native}
                     for a in MODES} for p in scores}
        drift={p:{a:{k:sum(r["scores"][p][a][k]!=r["scores"]["full"][a][k] for r in rows.values()) for k in native}
                  for a in MODES} for p in scores if p!="full"}
        tables[tag]=dict(averages=averages,queries_with_changed_score=drift,native_checks=checks)
        outrows[tag]=rows
    for name,obj in (("quality.json",tables),("per-query.json.gz",outrows)):
        if verify:
            assert read(HERE/name)==obj
        else:
            write(HERE/name,obj)
    print({t:{k:round(p["averages"]["full"][k]["Recall@5"],6) for k in MODES} for t,p in tables.items()})

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true")
    main(cli.parse_args().verify)
