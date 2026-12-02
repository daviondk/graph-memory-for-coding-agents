"""Seal term-overlap rankings and token-budget schedules without benchmark labels."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
import json
from math import prod
from pathlib import Path
import re
import subprocess
import sys

HERE=Path(__file__).resolve().parent
BIND=HERE.parent/"binding"
sys.path.insert(0,str(BIND))
from cards import archive, digest

DROP=set("src lib tests test py js ts md main init java go cpp h rs cs rb".split())


def words(text):
    text=re.sub(r"([A-Z]+)([A-Z][a-z])",r"\1 \2",text)
    text=re.sub(r"([a-z0-9])([A-Z])",r"\1 \2",text)
    return {t for t in re.findall("[a-z]+|[0-9]+",text.lower()) if len(t)>1 and not t.isdigit()}-DROP


def project(row):
    files=row["files"]
    q=words(row["issue"])
    paths=[words(p) for p in files]
    df=Counter(t for terms in paths for t in terms)
    # Products are exponentiated scores. Taking their ratio gives the exact log-margin ordering.
    scores=[prod((Fraction(1+len(files),1+df[t]) for t in terms&q),start=Fraction(1)) for terms in paths]
    ranked=sorted(range(len(files)),key=scores.__getitem__,reverse=True)
    margin=scores[ranked[0]]/scores[ranked[1]] if len(files)>1 else Fraction(1)
    cards=row["cards"]
    graph=sorted(files,key=lambda p:Fraction(*cards[p]["score"]) if cards[p] else Fraction(0),reverse=True)
    return dict(id=row["id"],repo=row["repo"],n=len(files), margin=[margin.numerator,margin.denominator],
                lexical=digest(files[ranked[0]])[:16] if ranked else None,
                graph=digest(graph[0])[:16] if graph else None)


def run():
    data=json.loads(subprocess.check_output([sys.executable,"-B",str(BIND/"project_cards.py"),"--private-stdout"]))
    rows=[project(row) for row in data]
    multi=[r for r in rows if r["n"]>1]
    shuffle=lambda r:sha256(("r76/budget/"+r["id"]).encode()).hexdigest()
    for name,key in [("hash_order",shuffle),("margin_order",lambda r:(Fraction(*r["margin"]),shuffle(r)))]:
        for i,r in enumerate(sorted(multi,key=key)):r[name]=i
    return rows


if __name__=="__main__":
    rows=run()
    archive(HERE/"predictions.json.gz",rows,"--verify" in sys.argv)
    print("sealed",len(rows),"assignments")
