"""Label-free selection and text projection. Only hashes, anonymous IDs and numbers may be serialized."""
from collections import Counter
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata

HERE = Path(__file__).resolve().parent
EXP = HERE.parents[1]
PARENT = EXP/"graph_memory_round83/benchmark"
DATA = Path("D:/CodexResearch/x20-longmemeval-dretr/longmemeval_s_cleaned.json")
STOP = set("the and that this what when where which who with from for are was were have has had did does can could would should what their there then than about been they them how why into your yours mine you my me our his her its she him not of or to at is it be an as by on in a i".split())
WORD = re.compile(r"[^\W_]+(?:[-'\u2019][^\W_]+)*")
SECRET = re.compile(r"(?i)(?:\b(?:sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9_]{12,}|AKIA[A-Z0-9]{16})\b|(?:api[_ -]?key|password|access[_ -]?token)\s*[:=]\s*[^\s,;]{5,})")


def h(value):
    return hashlib.sha256(value if isinstance(value,bytes) else value.encode("utf-8")).hexdigest()


def read(path):
    if not isinstance(path,Path):
        path=HERE/path
    with (gzip.open if path.suffix==".gz" else open)(path,"rt",encoding="utf-8") as f:
        return json.load(f)


def store(name,obj,verify=False):
    path=HERE/name
    if verify:
        if read(path)!=obj:
            raise ValueError(f"{name} did not reproduce")
        return
    raw=json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()+b"\n"
    with path.open("xb") as f:
        f.write(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw)


def clean(s):
    s="".join(" " if unicodedata.category(c).startswith("C") else c for c in s)
    return " ".join(SECRET.sub("[redacted]", s.replace("<|","< |").replace("|>","| >")).split())


def terms(text):
    return {m.group().casefold() for m in WORD.finditer(text)
            if (len(m.group())>=2 or m.group().isdigit()) and m.group().casefold() not in STOP}


def selected():
    manifest=read(PARENT/"budget/seal.json")
    keys=PARENT/"budget/requests.json.gz"
    assert h(keys.read_bytes())==manifest["requests.json.gz"]
    blind=PARENT/"blind.json.gz"
    assert h(blind.read_bytes())==read(PARENT/"seal.json")["sha256"]["blind.json.gz"]
    panel=read(keys)["batches"]["answerable"]["test"]
    bank=read(blind)
    assert len(panel)==345
    out=[]
    for i in sorted(panel,key=lambda i:(h("840704|"+bank[i]["query_sha256"]),i))[:96]:
        r=bank[i]
        candidates=r["base"]["Papr"][:4]
        assert len(set(candidates))==4
        out.append((i,r["query_sha256"],candidates))
    return out


def extract(turns,weights):
    blocks=[]
    for role,content in turns:
        words=content.split()
        for start in range(0,len(words),45):
            text=" ".join(words[start:start+45])
            blocks.append((f"{role}: {text}",terms(text)&weights.keys()))
    used, covered=[],set()
    for _ in range(min(3,len(blocks))):
        def score(j):
            return sum(weights[t]*(1 if t in covered else 2) for t in blocks[j][1])
        best=max((j for j in range(len(blocks)) if j not in used),key=lambda j:(score(j),-j))
        used.append(best)
        covered.update(blocks[best][1])
    return "\n".join(blocks[j][0] for j in sorted(used))


def project(path=DATA):
    approved=selected()
    expected=read(PARENT/"sources.json")["files"]["longmemeval_s_cleaned.json"]
    with path.open("rb") as f:
        assert path.stat().st_size==expected[0] and hashlib.file_digest(f,"sha256").hexdigest()==expected[1]
    raw=read(path)
    output=[]
    for i,sha,ids in approved:
        row=raw[i]
        assert h(row["question"])==sha
        q=clean(row["question"])
        query_words=terms(q)
        seen=set()
        docs={}
        df=Counter()
        for j,sid in enumerate(row["haystack_session_ids"]):
            if sid in seen:
                continue
            seen.add(sid)
            # Opaque source IDs are used only for equality. Do not copy metadata from turns.
            turns=[(t["role"],clean(t["content"])) for t in row["haystack_sessions"][j]
                   if t["role"] in ("user","assistant") and isinstance(t["content"],str)]
            present=set()
            for _,text in turns:
                present.update(terms(text)&query_words)
            df.update(present)
            if j in ids:
                docs[j]=turns
        weights={w:round(1000*(1+math.log((len(seen)+1)/(df[w]+1)))) for w in sorted(query_words)}
        fragments={j:extract(docs[j],weights) for j in ids}
        order=sorted(ids[1:],key=lambda j:h(f"840705|{sha}|{j}"))
        output.append({"id":i,"sha":sha,"ids":ids,"order":order,"question":q,
                       "qdate":clean(row["question_date"]),"weights":weights,"pieces":fragments,
                       "dates":{j:clean(row["haystack_dates"][j]) for j in ids}})
    return output


def safe_rows(rows):
    return [{"id":r["id"],"sha":r["sha"],"ids":r["ids"],"order":r["order"],
             "question_clean_sha":h(r["question"]),"date_sha":h(r["qdate"]),
             "fragment_sha":[h(r["pieces"][j]) for j in r["ids"]],
             "source_date_sha":[h(r["dates"][j]) for j in r["ids"]]} for r in rows]


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--data",type=Path,default=DATA)
    args=parser.parse_args()
    store("selection.json.gz",safe_rows(project(args.data)),args.verify)
    print("Selected 96 questions from 345 eligible rows; 384 dated excerpt digests")

