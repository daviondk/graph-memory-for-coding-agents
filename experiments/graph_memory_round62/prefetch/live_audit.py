"""Audit declaration coordinates across all pinned usage documentation; save only metadata."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from shared import HERE,read,dump,get
from live_inputs import BASE,PATTERN

def main():
    tree=json_tree()
    queries=read(HERE/"live-tasks.json.gz")
    cards=read(HERE/"live-cards.json")
    marks=set((kind,n) for c in cards.values() for _,kind,n in c["entries"])
    rows=defaultdict(list)
    hashes={}
    def one(path):
        url=f"https://raw.githubusercontent.com/sphinx-doc/sphinx/{BASE}/{path}"
        text=get(url)
        lines=text.decode("utf8").splitlines()
        found=[]
        for i,line in enumerate(lines):
            m=PATTERN.fullmatch(line)
            if not m or m.groups() not in marks:continue
            options=[]
            for opt in lines[i+1:]:
                if not opt.lstrip().startswith(":") or not opt[:1].isspace():break
                options.append(opt.strip().split()[0])
            found.append((m.groups(),dict(path=path,line=i+1,noindex=":noindex:" in options)))
        return path,sha256(text).hexdigest(),found
    with ThreadPoolExecutor(max_workers=8) as pool:
        for path,h,found in pool.map(one,tree):
            hashes[path]=h
            for key,loc in found:rows[" ".join(key)].append(loc)
    answers={t["id"]:str(t["gold"]) for t in queries}
    keep=set()
    for q in queries:
        page,line=q["gold"]
        path=cards[page]["path"]
        _,kind,name=next(r for r in cards[page]["entries"] if r[0]==line)
        opts=rows[kind+" "+name]
        match=next(o for o in opts if o["path"]==path and o["line"]==line)
        if len(opts)==1 and not match["noindex"]: keep.add(q["id"])
    live=read(HERE/"live-results.json")
    counts={arm:sum(r["hit"] for r in live["items"] if r["id"] in keep and r["arm"]==arm) for arm in ("mru","singleton")}
    dump("live-label-audit.json",dict(files_sha256=hashes,locations=rows,retained=sorted(keep),
         excluded=sorted(set(answers)-keep),resolved_on_unambiguous=counts))
    print("Globally unique in this subtree:",len(keep),counts)


def json_tree():
    import json
    api=f"https://api.github.com/repos/sphinx-doc/sphinx/git/trees/{BASE}?recursive=1"
    tree=json.loads(get(api))
    assert not tree["truncated"]
    return sorted(r["path"] for r in tree["tree"] if r["type"]=="blob" and r["path"].startswith("doc/usage/") and r["path"].endswith(".rst"))


if __name__=="__main__":
    main()
