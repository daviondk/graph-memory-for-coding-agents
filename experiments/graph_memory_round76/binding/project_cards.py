"""Reproject eligible prior issues. Official target patch/test fields are never requested."""
from fractions import Fraction
import sys
from cards import HERE,archive,digest,encode,public

EXP=HERE.parents[1]
sys.path.insert(0,str(EXP/"graph_memory_round75/withdraw"))
from project import BASE,R74,SOTA,WORDS,extract,feedback,first_user,get_roster,pl,read


def build():
    sys.path[:0]=[str(SOTA/"prior_files"),str(SOTA/"vibe_memory"),str(BASE/"scripts")]
    from policy import valid
    controls={r["id"]:r for r in read(R74/"official/predictions.json.gz")["rows"]}
    available={i for _,i,s in read(R74/"official/history-ledger.json.gz")["rows"] if s=="submitted"}
    assert len(controls)==111 and not available.intersection(controls)
    issues={i:t for i,t in pl.read_parquet(BASE/"benchmark/test.parquet",columns=["instance_id","problem_statement"]).iter_rows()}
    history=get_roster(BASE)[0]
    rows=[]
    for repo in sorted({s["repo"] for s in controls.values()}):
        records=[]
        for pr,i,rel,_,_ in history.get(repo,[]):
            if i not in available:continue
            f=BASE/"benchmark"/rel
            raw,status=first_user(f)
            assert status=="ok"
            words,status=extract(raw)
            assert status=="ok"
            paths,status=feedback(f,valid)
            assert status=="submitted"
            records.append((pr,words,set(paths)))
        for i,s in sorted(controls.items()):
            if s["repo"]!=repo:continue
            q=WORDS.findall(issues[i].lower())[:80] if s["status"]=="ok" else []
            num=int(i.rsplit("-",1)[-1])
            past=[e for e in records if e[0]<num]
            ids={digest(p)[:16]:p for _,_,ps in past for p in ps}
            files=[ids[h] for h in s["arms"]["mix_fifo"]]
            menu=set(files)
            cards={}
            for p in files:
                recent=[e for e in past if p in e[2]][-2:]
                eligible=[(Fraction(len(set(q)&set(words)),len(set(q)|set(words))),pr,words) for pr,words,ps in recent if len(ps&menu)==1]
                if eligible:
                    score,pr,words=max(eligible)
                    cards[p]={"pr":pr,"text":" ".join(words[:24]),"score":[score.numerator,score.denominator]}
                else:cards[p]=None
            assert len(files)==len(menu) and len(files)<=3
            rows.append(dict(id=i,repo=repo,issue=" ".join(q),files=files,cards=cards))
    assert len(rows)==len(controls)
    return sorted(rows,key=lambda r:r["id"])


if __name__=="__main__":
    data=build()
    if "--private-stdout" in sys.argv:
        archive(HERE/"inputs.json.gz",[public(r) for r in data],True)
        sys.stdout.buffer.write(encode(data))
    else:
        archive(HERE/"inputs.json.gz",[public(r) for r in data],"--verify" in sys.argv)
        print("assigned",len(data),"menus",sum(bool(r["files"]) for r in data),"linked notes",sum(bool(c) for r in data for c in r["cards"].values()))
