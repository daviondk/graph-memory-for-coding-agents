from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"bitmap"))
from operators import sort_or_cohort
from panel import policies,read,save,windows


def select():
    cells=defaultdict(dict)
    counts=Counter()
    for w in windows():
        for mode,f,gs in policies(w):
            g=len(gs)
            if not 2<=g<=8:
                continue
            full=(1<<(1<<g))-1
            maps=sort_or_cohort(w["events"],f,gs,False)
            for p,bits in maps.items():
                flag=bits not in (0,full)
                counts["variable" if flag else "constant"]+=1
                if not flag:
                    continue
                band="2-4" if g<=4 else "5-6" if g<=6 else "7-8"
                cell=(w["run"],mode,band)
                key=sha256(f"R73-probe|{w['run']}|{mode}|{w['session']}|{w['stop']}|{p}".encode()).hexdigest()
                prev=cells[cell].get(w["task"])
                if prev is None or key<prev["key"]:
                    cells[cell][w["task"]]=dict(key=key,p=p,g=g,truth=hex(bits),band=band,mode=mode,
                       **{k:w[k] for k in ("run","session","task","stop")})
    return dict(counts=counts,rows=[r for k,c in sorted(cells.items()) for r in sorted(c.values(),key=lambda x:x["key"])[:4]])


if __name__=="__main__":
    result=select()
    save(HERE/"roster.json.gz",result,"--verify" in sys.argv)
    print(result["counts"],len(result["rows"]))
