"""Audit the article's Bug-N base using the prior pinned roster and a separate prediction seal."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from collect import HERE,SCRATCH,digest,git,read,tree,write
from rank_bugs import INVENTORY_SHA,POLICY_SHA,anchors,apply_policy,bm25,project

AMENDMENT="bb9a2e065e93529cb50482f4f61cb2550b7bce9003c454c581792d3bef8f208b"


def fetch(phase):
    inventory=read("inventory.json.gz")["selected"]
    old=read("source.json.gz")["rows"]
    if phase=="labels":
        seal=read("article-seal.json")
        assert seal["ranks"]==digest((HERE/"article-ranks.json.gz").read_bytes())
        assert seal["source"]==digest((HERE/"article-source.json.gz").read_bytes())
    rows,failures,ancestry={},{},{}
    for project_name in sorted({r["project"] for r in inventory.values()}):
        ids=[q for q in sorted(inventory) if inventory[q]["project"]==project_name]
        with TemporaryDirectory(dir=SCRATCH,prefix="article-") as work:
            folder=Path(work)
            git(folder,"init","--bare","--quiet")
            url=inventory[ids[0]]["url"]
            git(folder,"remote","add","origin",url)
            git(folder,"config","remote.origin.promisor","true")
            git(folder,"config","remote.origin.partialclonefilter","blob:none")
            want={inventory[q]["tag_bug"] for q in ids}
            if phase=="labels":
                want.update(inventory[q]["tag_fix"] for q in ids)
            git(folder,"fetch","--quiet","--depth=4","--no-tags","--filter=blob:none","origin",*sorted(want))
            for q in ids:
                r=inventory[q]
                base=r["tag_bug"]
                oldbase=git(folder,"rev-parse",base+"^1").decode().strip()
                assert oldbase==old[q]["base"]
                if phase=="source":
                    touched=git(folder,"diff","--name-only","--no-renames","--diff-filter=AMT","-z",oldbase,base)
                    names=sorted(v.decode("utf8","surrogateescape") for v in touched.split(b"\0") if v)
                    prior=old[q]["past"]
                    incident=[[base,len(names),names if 2<=len(names)<=20 else []]]+prior
                    rows[q]=dict(base=base,tree=tree(folder,base),past=incident[:64],
                                 boundary=incident[64][0] if len(incident)>64 else old[q]["boundary"],
                                 parent=oldbase)
                else:
                    commit=r["tag_fix"]
                    info=git(folder,"cat-file","-p",commit).split(b"\n\n",1)[0].splitlines()
                    parents=[v.split()[1].decode() for v in info if v.startswith(b"parent ")]
                    delta=git(folder,"diff","--name-only","--no-renames","-z",base,commit)
                    clean=sorted(v.decode("utf8","surrogateescape") for v in delta.split(b"\0") if v)
                    ancestry[q]=dict(buggy=base,cli_base=oldbase,fix=commit,fix_parents=parents,
                                     tag_diff=clean)
                    if parents==[base] and clean: rows[q]=clean
                    else: failures[q]="cleantag_parent_mismatch" if parents!=[base] else "empty_clean_patch"
        print(phase,project_name,len(ids),flush=True)
    return dict(rows=rows,failures=failures,**({"ancestry":ancestry} if phase=="labels" else {}))


def predict(verify):
    registry=read("inventory.json.gz")["selected"]
    snapshots=read("article-source.json.gz")["rows"]
    output,actors={},{}
    for q,r in sorted(snapshots.items()):
        row=registry[q]; pool=bm25(row["terms"],r["tree"])
        paths=[p for p,v in pool]
        found=anchors(row["mentions"],r["tree"])
        literal=sorted({p for p,how in found.values()})
        inferred=literal or ([paths[0]] if pool and pool[0][1]>0 else [])
        actors[q]=dict(pool=pool,anchor_matches=found,stored={})
        output[q]={}
        for mode,active in (("explicit",literal),("with_inferred",inferred)):
            data=project(r["past"],paths,active)
            ranked,coverage=apply_policy(q,data)
            actors[q]["stored"][mode]=dict(anchors=active,events=data["events"],coverage=coverage)
            output[q][mode]=ranked
    write("article-actor-inputs.json.gz",actors,verify);write("article-ranks.json.gz",output,verify)
    seal=dict(amendment=AMENDMENT,queries=len(output),registry=INVENTORY_SHA,policy=POLICY_SHA,
              actor=digest((HERE/"rank_bugs.py").read_bytes()),parser=digest((HERE/"article_base.py").read_bytes()),
              source=digest((HERE/"article-source.json.gz").read_bytes()),
              projection=digest((HERE/"article-actor-inputs.json.gz").read_bytes()),
              ranks=digest((HERE/"article-ranks.json.gz").read_bytes()))
    write("article-seal.json",seal,verify); print(seal)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("phase",choices=("source","rank","labels"))
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    assert digest((HERE/"ARTICLE_BASE_PROTOCOL_RU.md").read_bytes())==AMENDMENT
    assert digest((HERE/"inventory.json.gz").read_bytes())==INVENTORY_SHA
    if args.phase=="rank": predict(args.verify)
    else: write("article-"+args.phase+".json.gz",fetch(args.phase),args.verify)
