"""Select the reserved benign panel with author-text columns and prior repository exclusions."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
HERE=Path(__file__).resolve().parent
Q=HERE.parent/"quality"
sys.path.insert(0,str(Q/"multi"))
from select_tasks import EXT,digest,load_part,read,words,write


def run(verify):
    source=read(Q/"multi/roster.json")
    reserved={q for q,reason in source["excluded"].items() if reason=="panel_cap"}
    seen={r["repo"].lower() for f in (Q/"roster.json",Q/"multi/roster.json") for r in read(f)["pins"].values()}
    pool={}
    for lang,ext in EXT.items():
        rows,sha=load_part(lang,["instance_id","repo","base_commit","problem_statement"])
        assert sha==source["source_sha256"][lang]
        endings="|".join(re.escape(s) for s in ext)
        for row in rows:
            q=row["instance_id"]
            if q not in reserved:
                continue
            issue=row["problem_statement"] or ""
            mentions=re.findall(r"[a-zA-Z0-9_./\\-]+(?:"+endings+r")\b",issue,flags=re.I)
            assert mentions and q not in pool
            pool[q]=dict(repo=row["repo"],base=row["base_commit"],language=lang,
                         query_words=sorted(set(words(issue))),mentions=list(dict.fromkeys(mentions)),issue_sha256=digest(issue.encode()))
    assert set(pool)==reserved
    counts=Counter()
    tasks={}
    removed={}
    for q in sorted(pool,key=lambda key:digest(key.encode())):
        row=pool[q]
        repo=row["repo"].lower()
        if repo in seen:
            removed[q]="prior_panel_repo"
        elif counts[repo]>=2:
            removed[q]="repo_cap"
        else:
            counts[repo]+=1
            tasks[q]=row
    records={"cohort.json.gz":tasks,"roster.json":{"reserved":len(reserved),"repos":len(counts),"excluded":removed,
             "source_sha256":source["source_sha256"],"pins":{q:{k:r[k] for k in ("repo","base","language")} for q,r in tasks.items()}}}
    for path,obj in records.items():
        if verify:
            assert read(HERE/path)==obj
        else:
            write(HERE/path,obj)
    print("Selected",len(tasks),"from",len(counts),"repositories;",len(removed),"excluded",flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    run(cli.parse_args().verify)
