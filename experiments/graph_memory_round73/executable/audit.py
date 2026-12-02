"""Independent post-grade audit of split collisions, trace selection, equal budgets and paired outcomes."""
import ast
from fractions import Fraction
from itertools import product
from sources import ARMS,HERE,LOCAL,one,read,sha,store

def lev(a,b):
    # Diagonals indexed by prefixes of a; independent full dynamic-programming table.
    table=[list(range(len(b)+1))]
    for i,x in enumerate(a,1):
        row=[i]
        for j,y in enumerate(b,1):
            row.append(min(row[-1]+1,table[-1][j]+1,table[-1][j-1]+(x!=y)))
        table.append(row)
    return table[-1][-1]

def main():
    roster=read(HERE/"roster.json");panel=read(LOCAL/"panel.json.gz")
    evidence=read(HERE/"evidence.json.gz");plans=read(HERE/"plan-index.json.gz")
    drafts=read(HERE/"drafts.json.gz");decisions=read(HERE/"decisions.json.gz")
    outcomes=read(HERE/"test-outcomes.json.gz");tasks=read(HERE/"by-task.json.gz");r=read(HERE/"results.json")
    qc={"n":0,"public":0,"heldout":0,"different_packs":0,"split_arg_duplicates":0,
        "complex_overlap_tasks":[],"different_nonempty_code":0,"different_hidden_vectors":0,
        "changed_strong_results":[],"full_repairs_by_arm":{m:[] for m in ARMS},"regressions_by_arm":{m:[] for m in ARMS},
        "wins_over_empty":{m:[] for m in ARMS[1:]},"losses_to_empty":{m:[] for m in ARMS[1:]},
        "explicit_keep":{m:0 for m in ARMS},"identical_response_after_fence_removal":{m:0 for m in ARMS}}
    for slug in roster["selected"]:
        m=roster["candidates"][slug];q=panel[slug]
        _,meta,_,author=one(slug)
        assert meta==m and "heldout" not in q and "tests" not in q
        a={x["name"]:x for x in author}
        pub=set(m["public"]);priv=set(m["heldout"])
        assert pub.isdisjoint(priv) and pub|priv==set(a)
        assert pub=={x["name"] for x in q["public"]}
        duplicates=sum(any(ast.literal_eval(a[i]["args"])==ast.literal_eval(a[j]["args"]) for j in pub) for i in priv)
        if duplicates:qc["complex_overlap_tasks"].append(slug)
        qc["split_arg_duplicates"]+=duplicates;qc["public"]+=len(pub);qc["heldout"]+=len(priv)
        obs=evidence[slug]["records"];written=evidence[slug]["selected"]
        g=[i for i in range(len(obs)) if obs[i]["match"]];b=[i for i in range(len(obs)) if not obs[i]["match"]]
        last=sorted((g[-1],b[-1])) if g and b else [len(obs)-2,len(obs)-1]
        assert written["empty"]==[] and written["last_failure"]==[(b or g)[-1]] and written["recent_pair"]==last
        if g and b:
            options=[]
            for i,j in product(g,b):
                aa=set(obs[i]["lines"]);bb=set(obs[j]["lines"]);den=len(aa|bb)
                quality=(Fraction(len(aa&bb),den) if den else Fraction(1),-lev(obs[i]["args"],obs[j]["args"]),max(i,j),min(i,j))
                options.append((quality,sorted((i,j))))
            nearest=max(options)[1]
        else:nearest=last
        assert nearest==written["nearby_pair"]
        packs=plans[slug]["arms"];assert len({p["input_tokens"] for p in packs.values()})==1
        assert set(p["sha"] for p in packs.values())==set(decisions[slug])
        assert all(decisions[slug][p["sha"]]["n_input"]==p["input_tokens"] for p in packs.values())
        qc["different_packs"]+=packs["nearby_pair"]["sha"]!=packs["recent_pair"]["sha"]
        result=tasks[slug];weak=result["recent_pair"];near=result["nearby_pair"]
        d=outcomes[slug]
        qc["different_nonempty_code"]+=weak["code_hash"]!=near["code_hash"] and "unapproved" not in (weak["code_hash"],near["code_hash"])
        if any(d[weak["code_hash"]]["labels"][u]!=d[near["code_hash"]]["labels"][u] for u in priv):qc["different_hidden_vectors"]+=1
        if weak["all_hidden"]!=near["all_hidden"]:qc["changed_strong_results"].append(slug)
        for arm in ("draft",)+ARMS:
            off=d[result[arm]["code_hash"]]["labels"]
            assert all(off[n] for n in priv)==result[arm]["all_hidden"]
            assert all(off.values())==result[arm]["all_tests"]
            if arm!="draft":
                if result[arm]["all_hidden"] and not result["draft"]["all_hidden"]:qc["full_repairs_by_arm"][arm].append(slug)
                if result["draft"]["all_hidden"] and not result[arm]["all_hidden"]:qc["regressions_by_arm"][arm].append(slug)
                response=decisions[slug][packs[arm]["sha"]]["text"].strip()
                fence=chr(96)*3
                def normalized(text):
                    return text.split("\n",1)[-1].split(fence,1)[0].strip() if text.startswith(fence) else text.strip()
                qc["explicit_keep"][arm]+=response=="KEEP"
                qc["identical_response_after_fence_removal"][arm]+=response=="KEEP" or normalized(response)==normalized(drafts[slug]["text"])
                if arm!="empty":
                    if result[arm]["all_hidden"] and not result["empty"]["all_hidden"]:qc["wins_over_empty"][arm].append(slug)
                    if result["empty"]["all_hidden"] and not result[arm]["all_hidden"]:qc["losses_to_empty"][arm].append(slug)
        qc["n"]+=1
    assert qc["n"]==r["n"] and qc["public"]+qc["heldout"]==r["methods"]
    qc["sources"]={p:sha((HERE/p).read_bytes()) for p in ("results.json","by-task.json.gz","test-outcomes.json.gz","decision-seal.json")}
    store(HERE/"audit.json",qc)
    print(qc)

if __name__=="__main__":
    main()
