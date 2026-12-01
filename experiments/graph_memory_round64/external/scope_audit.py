"""Inspect the two mismatching tag parents without adding them to the preregistered subset."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from collect import SCRATCH,git,read,write


def run():
    release=read("article-labels.json.gz")
    roster=read("inventory.json.gz")["selected"]
    old=read("labels.json.gz")["rows"]
    matched=release["rows"]
    descrip={}
    for q in sorted(release["failures"]):
        row=release["ancestry"][q]; orig=roster[q]
        assert len(row["fix_parents"])==1
        base,mid,fix=row["buggy"],row["fix_parents"][0],row["fix"]
        with TemporaryDirectory(dir=SCRATCH) as tmp:
            repo=Path(tmp)
            git(repo,"init","--bare","--quiet")
            git(repo,"remote","add","origin",orig["url"])
            git(repo,"config","remote.origin.promisor","true")
            git(repo,"config","remote.origin.partialclonefilter","blob:none")
            git(repo,"fetch","--quiet","--depth=66","--no-tags","--filter=blob:none","origin",base,mid,fix)
            chain=git(repo,"rev-list","--first-parent","-n","66",fix).decode().splitlines()
            before,after=[git(repo,"rev-parse",sha+"^{tree}").decode().strip() for sha in (base,mid)]
            def diff(a,b):
                raw=git(repo,"diff","--name-only","--no-renames","-z",a,b)
                return sorted(t.decode("utf8","surrogateescape") for t in raw.split(b"\0") if t)
            descrip[q]=dict(buggy_to_fix_paths=row["tag_diff"], direct_fix_paths=diff(mid,fix),
                            intervening_paths=diff(base,mid),tag_tree=before,parent_tree=after,
                            matching_trees=before==after,first_parent_distance=chain.index(base) if base in chain else None)
    return dict(strict_n=len(matched),equal_old_and_new_targets=sum(old[q]==v for q,v in matched.items()),
                old_path_occurrences_on_strict_subset=sum(len(old[q]) for q in matched),
                new_path_occurrences=sum(map(len,matched.values())),excluded=descrip)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    result=run();write("scope-audit.json",result,args.verify)
    print(result)
