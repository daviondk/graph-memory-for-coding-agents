"""Post-scoring localization of model-visible lines against the author's diff."""
import argparse
from difflib import SequenceMatcher
from grade import get_text
from source import ARM,TASKS,read,store

def diagnostics():
    rows={}
    native=read("native.json.gz")
    for t,r in zip(TASKS,read("trajectories.json.gz")):
        m=native[t["id"]]
        changes={}
        for path in m["author_paths"]:
            base=get_text(t,t["parent"],path).splitlines()
            fixed=get_text(t,t["target"],path).splitlines()
            matcher=SequenceMatcher(None,base,fixed,autojunk=False)
            edits=[]
            for tag,a,b,c,d in matcher.get_opcodes():
                if tag=="equal":
                    continue
                # Introduced lines have no old address. Record nearest existing line on either side.
                numbers=list(range(a+1,b+1)) if a<b else [i for i in (a,a+1) if 1<=i<=len(base)]
                edits.append({"base":numbers,"operation":tag})
            changes[path]=edits
        overlap={}
        for arm in ARM:
            windows=r["arms"][arm]["windows"]
            spans=[(k.split(":")[0],set(r["views"][k])) for k in windows]
            overlap[arm]={"changed_file":any(k in changes for k,s in spans),
                "visible_edit":any(s.intersection(e["base"]) for k,s in spans for e in changes.get(k,[])),
                "selected_edit":any(k in changes and any(set(range(lo,hi+1)).intersection(e["base"]) for e in changes[k])
                                    for k,lo,hi,_ in r["arms"][arm]["edits"])}
        rows[t["id"]]={"changed_spans":changes,"overlap":overlap}
    return rows

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    store("diagnostics.json.gz",diagnostics(),args.verify)

