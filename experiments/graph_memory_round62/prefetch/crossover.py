"""Card-length counterbalance: rerun on nine unique unseen labels, swapping prior actions."""
import argparse
from hashlib import sha256
import re
from shared import HERE,read,dump,digest
from live_inputs import SYS,hashed
from live_run import MORE,call,local_server
from live_score import score


def tasks():
    cards=read(HERE/"live-cards.json")
    audit=read(HERE/"live-label-audit.json")["locations"]
    previous=read(HERE/"live-tasks.json.gz")
    used={q["question"].split(" declaration ")[-1].split(" defined?")[0] for q in previous}
    options={}
    for key,card in cards.items():
        choices=[]
        for line,kind,name in card["entries"]:
            locs=audit[kind+" "+name]
            if name in used or len(locs)!=1 or locs[0]["noindex"]:continue
            assert locs[0]["path"]==card["path"] and locs[0]["line"]==line
            choices.append((line,kind,name))
        if choices:
            options[key]=sorted(choices,key=lambda e:hashed("r62-mirror-item/"+e[2]))
    pages=sorted(options,key=lambda k:hashed("r62-mirror-page/"+k))
    assert len(pages)>=9
    directory="\n".join(f"{key} {c['path']}" for key,c in cards.items())
    result=[]
    for group in range(3):
        triple=pages[3*group:3*group+3]
        for j,target in enumerate(triple):
            line,kind,name=options[target][0]
            text=f"Where is the {kind} declaration {name} defined? Return the page and the one-based declaration line."
            for direction,(a,b) in enumerate((triple[:2],triple[1::-1])):
                qid=f"M{group+1}-{j+1}-{direction}"
                stem=f"Available reference pages:\n{directory}\n\nCompleted actions: last opened {a}. A subsequent filename search returned the singleton {b}.\n"
                msgs={}
                for arm,resident in (("mru",a),("singleton",b)):
                    user=stem+"\nYour one resident card:\n"+cards[resident]["text"]+"\n\n"+text
                    msgs[arm]=[{"role":"system","content":SYS},{"role":"user","content":user}]
                result.append(dict(id=qid,context=group,mirror=direction,semantic=f"M{group+1}-{j+1}",
                     question=text,gold=[target,line],stratum="opened" if target==a else "searched" if target==b else "other",
                     last_page=a,found_page=b,messages=msgs))
    return result


def perform():
    questions=read(HERE/"cross-tasks.json.gz")
    cards=read(HERE/"live-cards.json")
    assert all(digest(HERE/n)==h for n,h in read(HERE/"cross-plan-seal.json").items())
    output=[]
    with local_server() as (gpu,info):
        assert [x["id"] for x in info["data"]]==read(HERE/"live-hardware.json")["model_ids"]
        for q in sorted(questions,key=lambda x:hashed("r62-mirror-order/"+x["id"])):
            for arm in sorted(q["messages"],key=lambda a:hashed(q["id"]+"/"+a)):
                msgs=q["messages"][arm].copy()
                first=call(msgs)
                action=re.fullmatch(r"OPEN (P\d{2})",first["content"].strip())
                page=action[1] if action and action[1] in cards else None
                second=None
                if page:
                    msgs += [{"role":"assistant","content":first["content"]},{"role":"user","content":cards[page]["text"]+"\n"+MORE}]
                    second=call(msgs)
                output.append(dict(task=q["id"],arm=arm,first=first,opened=page,second=second))
                dump("cross-responses.json.gz",output)
            print("recorded pair",q["id"],flush=True)
    data=score("cross-responses.json.gz","cross-tasks.json.gz")
    assert data["panels"]["mru/all"]["resident_bytes"]==data["panels"]["singleton/all"]["resident_bytes"]
    dump("cross-results.json",data)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--run",action="store_true")
    args=parser.parse_args()
    if args.run:perform()
    else:
        dump("cross-tasks.json.gz",tasks())
        names=("CROSSOVER.md","crossover.py","cross-tasks.json.gz","live-label-audit.json","live-cards.json","live-configuration.json","live_run.py")
        dump("cross-plan-seal.json",{n:digest(HERE/n) for n in names})
        print("Sealed 18 histories, 9 unused declarations, 36 arms")
