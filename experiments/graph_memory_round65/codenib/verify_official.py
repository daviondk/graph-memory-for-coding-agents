"""Independent recall/MRR check on full publisher path rankings and canonical gold file names."""
import ast
import json
from pathlib import Path
from collect import DISPATCH,EXP,HERE,digest,read,write
from predict import RULES
from links import project,targets,view

OFFICIAL=Path("D:/CodexResearch/x20-r63-codenib-input")
SHA={
 "baseline.py":"5a82f9a087eb90f9ada2ad6b6047fe8b9781b013749f3d176b1cbdbe7b7f05d1",
 "arb_full.json":"fcea25b52aa465da724c70d0f9e3880fe40e02408c57d393ae60f04e1ffa67d9",
 "rerank_4b_predictions.json.gz":"b8adbc296b4840d9fa9970e32856ad23ff836f2a0ade575f20b035f12c4f2881",
 "rerank_predictions.json.gz":"53cfda2afede0ea8ec87e8586d2b25898fb3edaab639d263af8e0a9983bd5cb7"
}
def check_fixtures():
    def test(anchor,body,files,expected):
        spec=project(anchor,"team/project",body)
        assert targets(spec,anchor,"team/project",files)==set(expected),(anchor,spec)
    test("src/p/m.py","from . import util\nimport model.blocks",["src/p/util.py","mono/foo/model/blocks.py"],["src/p/util.py","mono/foo/model/blocks.py"])
    test("m.py","import some.mod",["one/some/mod.py","two/some/mod.py"],[])
    test("a/main.ts","import z from './dir'; import('./x.js');",["a/dir/index.ts","a/x.ts","b/x.ts"],["a/dir/index.ts","a/x.ts"])
    test("crates/a/src/lib.rs","use crate::tools::helper::run;",["crates/b/src/tools/helper.rs","crates/a/src/tools.rs","crates/a/src/tools/helper.rs"],["crates/a/src/tools/helper.rs"])
    test("cmd/m.go",'import "github.com/team/project/util"',["util/a.go","util/a_test.go","other/a.go"],["util/a.go"])
    test("cmd/m.go",'import "github.com/team/project/util"',["util/a.go","util/b.go"],[])
    test("src/main/java/a/X.java","import static p.Q.run;",["src/main/java/p/Q.java","stuff/p/Q.java"],["src/main/java/p/Q.java"])
    assert view(b"x"*4096)=="" and view(b"x\n"+b"!"*4094)=="x\n"


def main():
    check_fixtures()
    for name,value in SHA.items():
        assert digest((OFFICIAL/name).read_bytes())==value
    compiler=ast.parse((OFFICIAL/"baseline.py").read_bytes())
    wanted={"recall_at","reciprocal_rank"}
    nodes=[f for f in compiler.body if isinstance(f,ast.FunctionDef) and f.name in wanted]
    assert len(nodes)==2
    scope={}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),"pinned ARB recall and reciprocal rank","exec"),scope)
    canonical=read(EXP/"graph_memory_round63/codenib/source_audit/canonical.json.gz")
    report=read(OFFICIAL/"arb_full.json")
    out={}
    for tag,source,publisher_name in (("base4","rerank_4b_predictions.json.gz","rerank_4b"),("base06","rerank_predictions.json.gz","rerank")):
        pool={r["sample_id"]:r for r in read(OFFICIAL/source)}
        rankings=read(HERE/(tag+"-ranks.json.gz")); our=read(HERE/(tag+"-graded.json.gz"))
        native=report["cases"][publisher_name]
        checked=0; original=0; maxerr=0.
        assert len(rankings)==len(our)==len(pool)==345
        for i,q in enumerate(report["case_order"]):
            result=pool[q];files=result["ranked_files"];gold=set(canonical[q]["gold_files"])
            assert result["base_commit"]==canonical[q]["base"] and result["repo"]==canonical[q]["repo"]
            assert len(files)==native["ranking_depth"][i]
            ref=dict(zip(report["metric_order"],native["metrics"][i],strict=True))
            for method in RULES:
                order=rankings[q]["orders"][method]
                full=[files[j] for j in order]+files[20:]
                actual={"Recall@"+str(k):scope["recall_at"](gold,full,k) for k in (1,5,10,20)}
                actual["MRR"]=scope["reciprocal_rank"](gold,full)
                actual["Hit@5"]=int(bool(gold&set(full[:5])))
                assert actual==our[q]["scores"][method]
                checked+=len(actual)
                if method=="native":
                    for m in ("Recall@5","Recall@10","Recall@20","MRR"):
                        err=abs(actual[m]-ref[m]);assert err<=1e-6
                        original+=1;maxerr=max(maxerr,err)
        out[tag]=dict(queries=len(pool),full_rank_metrics=checked,published_native_fields=original,max_rounding_error=maxerr)
    write("official-audit.json",dict(authors_source_sha256=SHA["baseline.py"],checks=out,parser_fixtures="pass"))
    print(out)


if __name__=="__main__":
    main()
