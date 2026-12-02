"""Look for near-identical correct submissions as sparse independent witnesses of a repair location."""
from util72 import LOCAL, MODES, digest, read, upstream, verify_seal, write
from design72 import clean
from grade72 import patch


def check(verify):
    verify_seal("decision-seal.json")
    official=upstream("private");panel=read("panel.json.gz",LOCAL);summary={};seen=0
    for q,c in panel.items():
        old=c["source"];rows=old.splitlines();matches=set()
        for raw in official[q]["python3"]:
            seen+=1
            right=clean(raw);other=right.splitlines()
            if len(other)!=len(rows):continue
            dif=[n for n,(a,b) in enumerate(zip(rows,other),1) if a!=b]
            if len(dif)!=1:continue
            n=dif[0];fixed,reason=patch(old,f"{n}|{other[n-1].lstrip()}")
            if fixed==right and reason=="applied":
                matches.add((n,digest(right)))
        lines=sorted({n for n,h in matches})
        summary[q]=dict(witnesses=sorted([n,h] for n,h in matches),locations=lines,
                        hits={m:bool(set(c["selected"][m])&set(lines)) for m in MODES})
    available=sum(bool(r["locations"]) for r in summary.values())
    result=dict(tasks=len(panel),solutions_considered=seen,witness_tasks=available,unique_locations=sum(len(r["locations"]) for r in summary.values()),
                hits={m:sum(r["hits"][m] for r in summary.values()) for m in MODES},rows=summary)
    write("reference-diagnostic.json",result,verify=verify)
    print({k:v for k,v in result.items() if k!="rows"})


if __name__=="__main__":
    import sys
    check("--verify" in sys.argv)
