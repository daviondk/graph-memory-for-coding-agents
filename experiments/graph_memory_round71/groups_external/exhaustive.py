"""Independent exact check of *all* legal source masks, including ungrouped control and rank gaps."""
import argparse
from collections import Counter
from core import HERE,SOURCES,ranks,read,save,windows


def audit(run):
    records=read(HERE/("windows-"+run+".json.gz"))
    ep={}; c=Counter()
    for w,row in zip(windows(run),records,strict=True):
        assert (w["session"],w["stop"],w["times"],w["blocks"])==(row["session"],row["stop"],row["stamps"],row["blocks"])
        es=w["events"];groups=w["blocks"];fixed=groups[-1]; free=(1<<len(es))-1-fixed
        aggregate={p:[0,0,0,0] for p in (int(s) for s in row["files"])}
        expected={}
        mask=free; n_i=n_g=0
        while True:
            kept=fixed|mask
            order=ranks(es,kept);n_i+=1
            g=all(kept&b in (0,b) for b in groups)
            n_g+=g
            for ix,p in enumerate(order):
                x=aggregate[p];x[0]|=1<<ix;x[1]+=1
                if g:x[2]|=1<<ix;x[3]+=1
            if mask==0:break
            mask=(mask-1)&free
        for p,(allbits,alln,groupbits,groupn) in aggregate.items():
            st=row["files"][str(p)]
            mini=(allbits&-allbits).bit_length();maxi=allbits.bit_length()
            assert [mini,maxi]==st[6:8] and int(alln<n_i)==st[2]
            assert hex(groupbits)==st[5] and int(groupn<n_g)==st[2] and groupbits&~allbits==0
            c["lost_any_rank_slots"]+=int(groupbits!=allbits)
            c["interior_change_equal_endpoints"]+=int(groupbits!=allbits and [mini,maxi]==st[:2])
            c["lost_slots"]+=(allbits^groupbits).bit_count()
            expected[str(p)]=hex(allbits)
        c.update(windows=1,files=len(aggregate),group_masks=n_g,independent_masks=n_i)
        ep.setdefault(w["session"],[]).append(expected)
    return dict(c),ep


if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--verify",action="store_true");opt=cli.parse_args()
    stats={}
    for run in SOURCES:
        totals,full=audit(run);stats[run]=totals
        save("independent-slots-"+run+".json.gz",full,opt.verify)
    save("exhaustive.json",stats,opt.verify)
    print(stats)
