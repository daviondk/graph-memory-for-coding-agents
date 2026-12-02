"""Post-hoc sensitivity: combine author-pytest on the public prefix with the registered hidden outcomes."""
from collections import Counter
import json
from unittest.mock import patch
from design68 import HERE,MODES,content,grader,h,read,save
import case_audit as original_audit

def main():
    rows=read(HERE/"roster.json"); sealed=read(HERE/"decisions.json"); hidden=read(HERE/"results.json")
    details={};summ={m:Counter() for m in ("baseline","first",*MODES)}
    for q in rows["tasks"]:
        sid=q["id"]
        # The R67 runner drops listed ordinals. Keep exactly public 0 and 1.
        public=q|{"public":[i for i in range(q["n"]) if i not in q["public"]]}
        case=sealed[sid];modes={"first":case["first"],**case["arms"]}
        tested={};resolved={}
        with patch.object(original_audit,"grade",grader),patch.object(grader,"HERE",HERE),patch.object(original_audit,"HERE",HERE):
            tested["baseline"]=original_audit.run(public,None,None);resolved["baseline"]="baseline"
            for m,act in modes.items():
                p=act["chosen"];fix=None
                if p: fix,_=grader.apply(content(p).decode("utf8"),act["edit"])
                key=h(p+"\0"+fix) if fix is not None else "baseline"
                if key not in tested:tested[key]=original_audit.run(public,p,fix)
                resolved[m]=key
        stat={}
        for m,key in resolved.items():
            hh=hidden["tasks"][sid]
            held_pass=hh["baseline" if m=="baseline" else "modes"]
            if m!="baseline":held_pass=held_pass[m]["hidden"]
            pub=tested[key]
            assert set(pub["cases"])=={"0","1"}
            all_ok=held_pass["pass_all"] and pub["pass_all"]
            stat[m]=dict(public_all=pub["pass_all"],held_all=held_pass["pass_all"],complete_all=all_ok)
            summ[m].update(public_all=int(pub["pass_all"]),held_all=int(held_pass["pass_all"]),complete_all=int(all_ok))
            if m!="baseline":
                summ[m]["red_to_green"]+=int(all_ok and not stat["baseline"]["complete_all"])
        details[sid]=dict(status=stat,source_to_run=resolved,public_runs=tested)
    answer=dict(summary=summ,tasks=details)
    save(HERE/"complete_suite.json",answer);print(summ)
if __name__=="__main__":
    main()
