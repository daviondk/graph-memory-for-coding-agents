"""Create frozen cards from declarative documentation coordinates; never read task patches."""
from collections import Counter
from hashlib import sha256
import re
from shared import HERE,digest,dump,get,read

BASE="5fb51fb1467dc5eea7505402c3c5d9b378d3b441"
PAGES=("autodoc","autosectionlabel","autosummary","coverage","doctest","extlinks","graphviz","inheritance","intersphinx","napoleon","todo","viewcode")
PATTERN=re.compile(r"^\s*\.\.\s+(confval|directive)::\s+([A-Za-z][A-Za-z0-9_.-]*)\s*$")
SYS="You navigate a frozen documentation index. A card lists declarations and their exact one-based source lines. Give the page ID and line for the requested declaration. Do not guess a line if you can open a relevant card. You can ask for ONE card using exactly OPEN Pxx. To finish use exactly ANSWER Pxx N. No other tools or text."
FORMATS=("mru","singleton")


def hashed(s):
    return sha256(s.encode()).hexdigest()


def generate():
    data=[]
    for stem in PAGES:
        path="doc/usage/extensions/"+stem+".rst"
        uri=f"https://raw.githubusercontent.com/sphinx-doc/sphinx/{BASE}/{path}"
        b=get(uri)
        declarations=[(i,m.group(1),m.group(2)) for i,line in enumerate(b.decode("utf8").splitlines(),1) if (m:=PATTERN.fullmatch(line))]
        limited=sorted(sorted(declarations,key=lambda t:hashed(f"{path}/{t[2]}"))[:18])
        if limited:
            data.append(dict(path=path,uri=uri,source_sha256=sha256(b).hexdigest(),
                             source_bytes=len(b),entries=limited))
    cards={f"P{i:02d}":x for i,x in enumerate(data,1)}
    counts=Counter(name for card in data for _,_,name in card["entries"])
    directory="\n".join(f"{key} {c['path']}" for key,c in cards.items())
    def card_text(key):
        rows=cards[key]["entries"]
        return f"Card {key} | "+cards[key]["path"]+"\n"+"\n".join(f"line {line} | {kind} {name}" for line,kind,name in rows)
    for k,c in cards.items():
        c["text"]=card_text(k)
    eligible=[k for k,c in cards.items() if any(counts[n]==1 for _,_,n in c["entries"])]
    assert len(eligible)>=4
    tasks=[]
    used=set()
    for context in range(4):
        order=sorted(eligible,key=lambda k:hashed(f"r62-context/{context}/{k}"))
        a,b,c=order[:3]
        for stratum,goal in zip(("opened","searched","other"),(a,b,c)):
            opts=sorted((t for t in cards[goal]["entries"] if counts[t[2]]==1 and t[2] not in used),
                        key=lambda t:hashed(f"r62-question/{context}/{stratum}/{t[2]}"))
            if not opts:
                opts=sorted(t for t in cards[goal]["entries"] if counts[t[2]]==1)
            line,kind,target=opts[0]
            used.add(target)
            qid=f"C{context+1}-{stratum}"
            question=f"Where is the {kind} declaration {target} defined? Return the page and the one-based declaration line."
            shared=f"Available reference pages:\n{directory}\n\nCompleted actions: last opened {a}. A subsequent filename search returned the singleton {b}.\n"
            messages={}
            for arm,cached in zip(FORMATS,(a,b)):
                user=shared+"\nYour one resident card:\n"+cards[cached]["text"]+"\n\n"+question
                messages[arm]=[{"role":"system","content":SYS},{"role":"user","content":user}]
            tasks.append(dict(id=qid,context=context,stratum=stratum,last_page=a,found_page=b,
                              question=question,gold=[goal,line],messages=messages))
    return cards,tasks


if __name__=="__main__":
    cards,tasks=generate()
    dump("live-cards.json",cards)
    dump("live-tasks.json.gz",tasks)
    dump("live-input-seal.json",{n:digest(HERE/n) for n in ("LIVE_PROTOCOL.md","live-cards.json","live-tasks.json.gz","live_inputs.py")})
    print("sealed",len(cards),"documentation cards and",len(tasks),"paired tasks")
