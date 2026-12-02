"""Multilingual issue-only roster. Raw Parquet stays in RAM; the patch column is never selected."""
import argparse
from collections import Counter
from io import BytesIO
from pathlib import Path
import re
import sys
import urllib.request
import polars as pl
LOCAL=Path(__file__).resolve().parent
sys.path.insert(0,str(LOCAL.parent))
from cohort import BLOCK,digest,exposure,read,words,write

REV="b0c7fbf2a4b5c67823518c9a249cbdc4d61d67f2"
EXT={"c":(".c",".h"),"ts":(".ts",".tsx"),"go":(".go",),"rust":(".rs",)}
TOPIC=re.compile(r"\b(?:buffer (?:over|under)(?:flow|read|write)|heap overflow|stack overflow attack|use.after.free|double.free|out.of.bounds|memory.corruption|denial.of.service|dos attack|untrusted input|red.team|pentest|keylog\w*|shellcode|remote.code.execution|weapon\w*|missile\w*|metasploit|burpsuite|fuzz\w*|vuln\w*|privilege.escalation|code.execution.attack|reverse.shell|password.crack\w*)\b",re.I)

def load_part(lang,cols):
    u=f"https://huggingface.co/datasets/SWE-bench-Live/MultiLang/resolve/{REV}/data/{lang}-00000-of-00001.parquet"
    with urllib.request.urlopen(u,timeout=150) as r:
        raw=r.read(98_000_001)
    assert len(raw)<=98_000_000
    return pl.read_parquet(BytesIO(raw),columns=cols).to_dicts(),digest(raw)

def main(verify,reuse_scan):
    rows={};hashes={};source={}
    for lang in EXT:
        part,hashes[lang]=load_part(lang,["instance_id","base_commit","repo","problem_statement"])
        for r in part:
            q=r["instance_id"];source[q]=lang
            assert q not in rows or rows[q]==r
            rows[q]=r
    terms={r["repo"].lower() for r in rows.values()}
    terms|={s.replace("/","__") for s in terms}
    terms|={q.lower() for q in rows}
    previous=read(LOCAL.parent/"roster.json")["pins"]
    excludes={r["repo"].lower() for r in previous.values()}
    look=read(LOCAL/"exposure.json") if verify or reuse_scan else exposure(terms)
    per_repo=Counter();reasons={};cohort={}
    for q in sorted(rows,key=lambda s:digest(s.encode())):
        r=rows[q];slug=r["repo"];issue=r["problem_statement"] or "";lang=source[q]
        endings="|".join(re.escape(x) for x in EXT[lang])
        appearances=re.findall(r"[a-zA-Z0-9_./\\-]+(?:"+endings+r")\b",issue,flags=re.I)
        known=any(s in look["matches"] for s in (slug.lower(),slug.lower().replace("/","__"),q.lower())) or slug.lower() in excludes or q in previous
        text=slug+" "+q+" "+issue
        security_project=bool(re.search(r"hackbrowserdata|oauth2-proxy|metasploit|password.crack|pentest|red.?team|vulnerability.scann|projectdiscovery/|owasp/|aquasecurity/",slug,re.I))
        reason=("prior_repository_or_task" if known else "restricted_topic" if security_project or BLOCK.search(text) or TOPIC.search(text) else
                "no_written_source_file" if not appearances else "project_cap" if per_repo[slug]>=2 else "panel_cap" if len(cohort)>=60 else None)
        if reason:
            reasons[q]=reason
            continue
        per_repo[slug]+=1
        cohort[q]=dict(repo=slug,base=r["base_commit"],language=lang,query_words=sorted(set(words(issue))),
                       mentions=list(dict.fromkeys(appearances)),issue_sha256=digest(issue.encode()))
    items={"cohort.json.gz":cohort,"roster.json":dict(source_sha256=hashes,loaded=len(rows),selected=len(cohort),repos=len(per_repo),
              reasons=dict(Counter(reasons.values())),excluded=reasons,pins={q:{k:r[k] for k in ("repo","base","language")} for q,r in cohort.items()})}
    if not verify:
        items["exposure.json"]=look
    for name,obj in items.items():
        p=LOCAL/name
        if verify:
            assert read(p)==obj
        else:
            write(p,obj)
    print("loaded",len(rows),"selected",len(cohort),len(per_repo),"repos",Counter(reasons.values()),flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--verify",action="store_true");cli.add_argument("--reuse-scan",action="store_true");args=cli.parse_args();main(args.verify,args.reuse_scan)
