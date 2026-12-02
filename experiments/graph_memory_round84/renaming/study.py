"""Compare exact expectations under a random injection with all 256 registered renamings."""
import argparse
from collections import Counter
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean, stdev
import sys
import numpy as np

HERE = Path(__file__).resolve().parent
ROUND = HERE.parent
sys.path.insert(0, str(ROUND/"codec"))
import snapshot
import tagcodec

MODES = ("Xor", "Fixed5", "Adaptive", "Fixed8")
N = 1 << 52


def tags(words, mode):
    t = {"Xor":0, "Fixed5":5, "Adaptive":5, "Fixed8":8}[mode]
    while True:
        residues = [x % (1 << t) for x in words]
        mass = max(residues.count(x) for x in residues)
        if mode != "Adaptive" or t + 1 + (mass - 1).bit_length() > 8:
            return t, residues
        t += 1


def renamed(ids, salt, panel, sid):
    occupied = set()
    mapping = {}
    collisions = 0
    for x in ids:
        attempt = 0
        while True:
            text = f"r84/renaming/{salt}/{panel}/{sid}/{x}/{attempt}"
            y = int(sha256(text.encode()).hexdigest()[:13], 16)
            if y not in occupied:
                break
            attempt += 1
        mappingsize = len(occupied)
        occupied.add(y)
        mapping[x] = y
        assert len(occupied) == mappingsize + 1
        collisions += attempt
    return mapping, collisions


def measure(salt, panel, data):
    count = {m:Counter() for m in MODES}
    redrawn = 0
    for sid, ids, sources in data:
        mapping, redraw = renamed(ids, salt, panel, sid)
        redrawn += redraw
        for row in sources:
            words = tuple(mapping[x] for x in row.words)
            for m, c in count.items():
                t, codes = tags(words, m)
                if salt < 4:
                    sketch, replies = tagcodec.encode(m, words)
                for _, nq in row.queries:
                    q = mapping[nq]
                    hit = q in words
                    possible = [i for i,v in enumerate(codes) if v == q % (1 << t)]
                    returned = (t + (len(possible)-1).bit_length()+7)//8 if hit else 0
                    if salt < 4:
                        assert tuple(possible)==tagcodec.candidates(m,sketch,q)
                        blob = replies[words.index(q)] if hit else None
                        assert tagcodec.recover(m,sketch,q,blob)==(words if hit else ())
                        assert returned==(len(blob) if hit else 0)
                    c.update(requests=1, hits=int(hit), sql=int(bool(possible)), second_byte=int(returned>1))
    return {m:dict(c) for m,c in count.items()}, redrawn


def distribution(values):
    return dict(mean=mean(values), mc_se=stdev(values)/len(values)**.5,
                min=min(values), max=max(values), q025_q50_q975=np.quantile(values,[.025,.5,.975]).tolist())


def compute():
    exact = snapshot.read(ROUND/"theory/results.json")["production"]
    p_miss, p_extra = {"Xor":Fraction(1)}, {"Xor":Fraction(0)}
    for m in MODES[1:]:
        theory = exact[m]["exact"]
        p_miss[m] = (N*Fraction(theory["coverage"])-5)/(N-5)
        assert p_miss[m]==Fraction(theory["conditional_miss_lookup"])
        p_extra[m] = Fraction(theory["multibyte_hit_probability"])
    report, ledger = {}, {}
    for panel in snapshot.PANELS:
        data = []
        for sid, _, _, records in snapshot.sessions(panel):
            xs = sorted({x for r in records for x in r.words} | {q for r in records for _,q in r.queries})
            rows = [r for r in records if len(r.words)==5 and r.queries]
            if rows:
                data.append((sid,xs,rows))
        rows = [measure(s,panel,data) for s in range(256)]
        ledger[panel] = rows
        ref = rows[0][0]["Xor"]
        n, h = ref["requests"], ref["hits"]
        stats = {}
        for m in MODES:
            calls = [r[0][m]["sql"] for r in rows]
            extras = [r[0][m]["second_byte"] for r in rows]
            diff = [r[0][m]["sql"]-r[0]["Fixed5"]["sql"] for r in rows]
            stats[m] = dict(expected_sql=str(h+(n-h)*p_miss[m]), expected_extra=str(h*p_extra[m]),
                            measured_sql=distribution(calls), measured_extra=distribution(extras),
                            sql_minus_fixed5=distribution(diff))
        report[panel] = dict(requests=n, hits=h, retries=sum(r[1] for r in rows), methods=stats)
    return report, ledger


def write_or_check(path, value, verify):
    raw = (json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode()
    if verify:
        old = path.read_bytes()
        assert raw == (gzip.decompress(old) if path.suffix==".gz" else old), path
    else:
        with path.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify",action="store_true")
    args = cli.parse_args()
    report, ledger = compute()
    write_or_check(HERE/"results.json",report,args.verify)
    write_or_check(HERE/"salts.json.gz",ledger,args.verify)
    for panel,r in report.items():
        a = r["methods"]["Adaptive"]
        print(panel,r["requests"],r["hits"],float(Fraction(a["expected_sql"])),a["measured_sql"])
