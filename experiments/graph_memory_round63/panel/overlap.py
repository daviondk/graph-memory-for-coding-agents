"""Audit canonical names in the previous local research releases without reading new histories."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
PRIMARY = ("Kozea/tinycss2", "scrapy/w3lib", "python-hyper/hpack", "un33k/python-slugify",
           "ubernostrum/webcolors", "untitaker/python-atomicwrites", "mewwts/addict", "samuelcolvin/dirty-equals")
RESERVE = ("clarete/forbiddenfruit",)
EXTENSIONS = {".json",".jsonl",".gz",".txt",".py",".md",".csv",".tsv",".toml",".yaml",".yml",".log",
              ".tex",".html",".bib",".sqlite",".sqlite3",".parquet",".zip"}
NEEDLES = {s: [v.lower().encode() for v in (s,s.replace("/", "__"))] for s in PRIMARY + RESERVE}
CARRY = max(len(v) for variants in NEEDLES.values() for v in variants)-1


def mentions(handle):
    tail = b""
    found = set()
    while chunk := handle.read(1 << 20):
        data = tail + chunk.lower()
        for slug,variants in NEEDLES.items():
            if slug not in found and any(v in data for v in variants):
                found.add(slug)
        tail = data[-CARRY:]
    return sorted(found)


def scan(path):
    hits = {}
    if path.suffix.lower()==".zip":
        with ZipFile(path) as archive:
            for info in archive.infolist():
                ext = Path(info.filename).suffix.lower()
                if info.is_dir() or ext not in EXTENSIONS or ext==".zip":
                    continue
                with archive.open(info) as member:
                    if ext==".gz":
                        with gzip.GzipFile(fileobj=member) as stream:
                            slugs = mentions(stream)
                    else:
                        slugs = mentions(member)
                if slugs:
                    hits[info.filename] = slugs
    else:
        with (gzip.open(path,"rb") if path.suffix.lower()==".gz" else path.open("rb")) as source:
            slugs = mentions(source)
        if slugs:
            hits["file"] = slugs
    return path.relative_to(EXP).as_posix(),hits


def inventory():
    r62 = EXP/"graph_memory_round62"
    prior = json.loads((r62/"rank_panel/exclusion.json").read_bytes())["prior_rosters"]
    prior["graph_memory_round62/rank_panel/heads.json"] = sorted(json.loads((r62/"rank_panel/heads.json").read_bytes()))
    names = {s.casefold() for subset in prior.values() for s in subset}
    assert len(names)==95 and names.isdisjoint(s.casefold() for s in PRIMARY+RESERVE)
    paths = sorted(p for branch in EXP.iterdir() if branch.is_dir() and branch!=HERE.parent
                   for p in branch.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS)
    hits = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for path,found in pool.map(scan,paths,buffersize=32):
            if found:
                hits[path] = found
    return dict(prior_rosters=prior,prior_unique=len(names),files=len(paths),
                listing_sha256=sha256("\n".join(p.relative_to(EXP).as_posix() for p in paths).encode()).hexdigest(),
                extension_counts=dict(Counter(p.suffix.lower() for p in paths)),exact_slug_mentions=hits)


if __name__=="__main__":
    result = inventory()
    out = HERE/"exclusion.json"
    assert not out.exists() or json.loads(out.read_bytes())==result
    out.write_bytes((json.dumps(result,sort_keys=True,indent=2)+"\n").encode())
    print(result["files"],"old files;",result["prior_unique"],"distinct names;",result["exact_slug_mentions"])
