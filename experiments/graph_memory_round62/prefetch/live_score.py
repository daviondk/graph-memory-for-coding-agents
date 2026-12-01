"""Grade only after all isolated solver responses have been captured; verify request integrity."""
from collections import Counter,defaultdict
from hashlib import sha256
import json
import re
from shared import HERE,read,dump
from live_run import MORE

def score(response_name="live-responses.json.gz", task_name="live-tasks.json.gz"):
    data=read(HERE/response_name)
    tasks={t["id"]:t for t in read(HERE/task_name)}
    cards=read(HERE/"live-cards.json")
    assert len(data)==len({(r["task"],r["arm"]) for r in data})==2*len(tasks)
    results=[]
    for r in data:
        q=tasks[r["task"]]
        msgs=q["messages"][r["arm"]].copy()
        def valid(response):
            assert sha256(json.dumps(msgs,sort_keys=True).encode()).hexdigest()==response["message_sha256"]
            return response["content"].strip()
        first=valid(r["first"])
        calls=[r["first"]]
        parsed=re.fullmatch(r"ANSWER (P\d{2}) ([1-9]\d*)",first)
        early=bool(parsed and [parsed[1],int(parsed[2])]==q["gold"])
        final=first
        if r["second"]:
            assert r["opened"] in cards and first=="OPEN "+r["opened"]
            msgs += [{"role":"assistant","content":r["first"]["content"]},{"role":"user","content":cards[r["opened"]]["text"]+"\n"+MORE}]
            final=valid(r["second"])
            calls.append(r["second"])
        answer=re.fullmatch(r"ANSWER (P\d{2}) ([1-9]\d*)",final)
        hit=bool(answer and [answer[1],int(answer[2])]==q["gold"])
        resident=q["last_page"] if r["arm"]=="mru" else q["found_page"]
        results.append(dict(id=r["task"],arm=r["arm"],stratum=q["stratum"],hit=int(hit),early=int(early),opens=int(r["opened"] is not None),
          valid=int(answer is not None),input=sum(v["usage"]["prompt_tokens"] for v in calls),output=sum(v["usage"]["completion_tokens"] for v in calls),
          resident_bytes=len(cards[resident]["text"].encode()),extra_speculative_read_bytes=0 if r["arm"]=="mru" else len(cards[q["found_page"]]["text"].encode()),
          optional_bytes=len(cards[r["opened"]]["text"].encode()) if r["opened"] else 0))
    panels={}
    for arm in ("mru","singleton"):
        for stratum in ("all","opened","searched","other"):
            subset=[r for r in results if r["arm"]==arm and (stratum=="all" or r["stratum"]==stratum)]
            panels[arm+"/"+stratum]={"n":len(subset),**{k:sum(r[k] for r in subset) for k in
                ("hit","early","opens","valid","input","output","resident_bytes","extra_speculative_read_bytes","optional_bytes")}}
    paired={}
    for k in ("hit","early","opens"):
        ar={(r["id"],r["arm"]):r[k] for r in results}
        deltas=Counter(ar[i,"singleton"]-ar[i,"mru"] for i in tasks)
        paired[k]=dict(positive=deltas[1],negative=deltas[-1],tied=deltas[0])
    return dict(panels=panels,paired=paired,items=results)

if __name__=="__main__":
    data=score()
    dump("live-results.json",data)
    print(data["panels"],data["paired"])
