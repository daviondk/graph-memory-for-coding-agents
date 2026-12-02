"""Frozen independent release/issue selection for explicit tree-search submissions."""
import io
import re
from collections import Counter
import polars as pl
from cohort import HERE,KNOWN,REPOS,UNSAFE,VER,list_objects,read,save,sha

ALTS=("verified/20250806_SWE-Exp_DeepSeek-V3","verified/20241221_codestory_midwit_claude-3-5-sonnet_swe-search")


def main():
    data=VER.read_bytes()
    assert sha(data)==read(HERE/"cohort.json")["metadata_sha256"]["verified"]
    table={r["instance_id"]:(r["repo"],r["problem_statement"]) for r in pl.read_parquet(io.BytesIO(data),columns=["instance_id","repo","problem_statement"]).iter_rows(named=True)}
    taken=KNOWN|{r["id"] for r in read(HERE/"cohort.json")["roster"]}
    picks,ledger=[],[]
    for rel,ext in zip(ALTS,(".json",".log")):
        pools={repo:[] for repo in REPOS}
        for r in list_objects(rel):
            r["release"]=rel
            found=re.fullmatch(re.escape(rel)+r"/trajs/([^/]+)"+re.escape(ext),r["key"])
            t=found[1] if found else None
            if t:
                r["id"]=t
            if not t or t not in table:
                why="not_official_issue_or_wrong_object"
            elif t in taken:
                why="excluded_prior"
            elif r["bytes"]>1500000:
                why="byte_cap"
            else:
                repo,question=table[t]
                r["repo"]=repo
                if repo not in pools:
                    why="out_of_scope_repo"
                elif not question.strip() or UNSAFE.search(question):
                    why="topic_or_missing"
                else:
                    why="eligible"
                    r["question_sha256"]=sha(question.encode())
                    pools[repo].append(r)
            r["status"]=why
            ledger.append(r)
        for group in pools.values():
            group.sort(key=lambda r:sha(("R72-native-alt|"+r["key"]).encode()))
        for i in range(2):
            for group in pools.values():
                if i<len(group):
                    r=group[i]
                    assert r["id"] not in taken
                    taken.add(r["id"])
                    picks.append(r)
    save(HERE/"alt-ledger.json.gz",ledger)
    save(HERE/"alt-cohort.json",dict(roster=picks,n=len(picks),bytes=sum(r["bytes"] for r in picks),sha256=sha((HERE/"alt-ledger.json.gz").read_bytes()),
                                     status_counts={k:dict(Counter(r["status"] for r in ledger if r["release"]==k)) for k in ALTS}))
    print(len(picks),sum(r["bytes"] for r in picks),sha((HERE/"alt-cohort.json").read_bytes()))


if __name__=="__main__":
    main()
