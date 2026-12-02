"""Independent per-address rational reconstruction, including the previous published baseline."""
from collections import Counter
from fractions import Fraction
from itertools import groupby
import sys
from predict import HERE, R70, read, save, panels


def weights(chunks, last):
    flat = [a for g in chunks for a in g]
    files = set(p for _, ps in flat for p in ps) - {last}
    out = {}
    for p in files:
        votes = [[Fraction(1, len(ps)) for _, ps in g if p in ps] for g in chunks]
        t, ps = max((t, ps) for t, ps in flat if p in ps)
        out[p] = (sum(sum(v) for v in votes), sum(max(v, default=0) for v in votes),
                  sum(sum(v, Fraction(0))/len(g) for v, g in zip(votes, chunks)), -t, ps.index(p))
    return [sorted(out, key=lambda p:(-out[p][i],*out[p][3:])) for i in range(3)]


def check():
    old = read(R70/"focus/predictions.json.gz")
    report = {}
    for name, bank in panels():
        frozen = read(HERE/(name+".json.gz"))
        counts = Counter()
        for sid, ep in bank.items():
            for s, _, _, _ in ep["reads"]:
                pred = frozen[sid][str(s)]
                prefix = [r for r in ep["reads"] if r[0]<s]
                assert all(t<s for t, *_ in prefix)
                complete = sorted((e,p) for _,e,p,ok in prefix if ok and e is not None and e<s)
                busy = any(e is None or s<=e for _,e,_,_ in prefix)
                if busy or not complete or complete[-1][1] is None:
                    assert pred["exclude"] == ("pending_read" if busy else "no_prior_complete")
                    counts["excluded_positions"] += 1
                    continue
                last = complete[-1][1]
                prior = [row for row in ep["searches"] if row[0]<s]
                chunks = [list(g) for k,g in groupby(prior[-16:], key=lambda row:sum(e<row[0] for e,_ in complete))]
                raw, cap, mean = weights(chunks,last)
                flat = prior[-16:]
                ix = 0
                reverse = []
                for n in map(len,reversed(chunks)):
                    reverse.append(flat[ix:ix+n])
                    ix += n
                def unique(seq):
                    return list(dict.fromkeys(seq))
                recent = unique(p for _,p in reversed(complete) if p is not None and p!=last)
                mru = unique(p for _,ps in reversed(prior) for p in ps if p!=last)
                expected = dict(raw=raw, cap=cap, mean=mean, reversed_cap=weights(reverse,last)[1], read_mru=recent,
                                search_mru=mru, read_first=unique(recent+mru), read_raw=unique(recent+raw),
                                read_cap=unique(recent+cap))
                assert pred["current"] == last and pred["orders"] == expected, (name,sid,s,[k for k in expected if pred["orders"][k]!=expected[k]])
                assert pred["nontrivial"] == any(len(g)>1 for g in chunks)
                counts["full_orders"] += len(expected)
                if name in old:
                    assert expected["read_first"] == old[name][sid][str(s)]["orders"]["background"]
                    counts["matching_R70_full_rank"] += 1
        report[name] = counts
    return report


if __name__ == "__main__":
    result=check()
    save(HERE/"audit.json",result,"--verify" in sys.argv)
    print(result)
