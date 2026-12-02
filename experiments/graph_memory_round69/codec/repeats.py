"""Summarize repeated-process blocks without treating adjacent SQLite requests as independent trials."""
import argparse
from statistics import median
from bench import HERE,read,save


def summarize(folder):
    timings=read(folder/"times.json.gz")
    report=read(folder/"results.json")
    out={}
    for name,panel in timings.items():
        modes={}
        for m,t in panel.items():
            n=report[name][m]["all"]["n"]
            samples=t["all"]
            assert len(samples)==6*n
            p95=[]
            for i in range(6):
                ordered=sorted(samples[i*n:(i+1)*n])
                p95.append(ordered[(95*n-1)//100]/1000)
            modes[m]=p95
        ratios=[r/t for r,t in zip(modes["raw"],modes["tagged"],strict=True)]
        out[name]={"p95_us_by_block":modes,"raw_over_tagged":ratios,"range":[min(ratios),max(ratios)],
                   "median_ratio":median(ratios),"tagged_faster_blocks":sum(x>1 for x in ratios)}
    return out


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    facts={folder.name:summarize(folder) for folder in (HERE,HERE.parent/"transfer")}
    save(HERE/"repeat-summary.json",facts,args.verify)
    for panel in facts.values():
        for name,f in panel.items():
            print(name,[round(x,2) for x in f["range"]],f["tagged_faster_blocks"])
