"""Verify every emitted file/line against raw model answers and repeat only the public tests."""
from collections import Counter
import json
from design68 import HERE,cohort,content,grader,h,read,save
from observe import observations

def replay():
    raw=read(HERE/"decisions.json"); calls=read(HERE/"calls.json"); roster=read(HERE/"roster.json")
    count=Counter(); logic=Counter();keys=set()
    for q in roster["tasks"]:
        sid=q["id"]; r=raw[sid];first=r["first"]
        for mode,step in [("first",first),*r["arms"].items()]:
            pick=calls[step["choice_call"]]
            assert pick["q"]==sid and pick["stage"]==("first-choice" if mode=="first" else "second-choice")
            assert h(sid+"\0"+pick["stage"]+"\0"+pick["token_sha"])==step["choice_call"]
            p=roster["candidates"][int(pick["text"])-1]
            assert p==step["chosen"]
            keys.add(step["choice_call"]);count["decoded_file_choices"]+=1
            if p is None:continue
            edit=calls[step["edit_call"]]
            assert edit["q"]==sid and edit["stage"]==("first-edit" if mode=="first" else "second-edit")
            assert h(sid+"\0"+edit["stage"]+"\0"+edit["token_sha"])==step["edit_call"]
            ans=edit["text"]
            with (cohort.REPO/p).open("rb") as f:raw_source=f.read(4096)
            assert h(raw_source)==step["source_sha256"]
            physical=raw_source.decode().splitlines()
            if ans=="0|KEEP":
                expected=first["edit"] if p==first["chosen"] else None
            else:
                number,sep,line=ans.partition("|")
                expected=None
                if number.isdigit() and 1<=int(number)<=len(physical) and sep and line.strip():
                    original=physical[int(number)-1]
                    if not any(x.startswith(('"""',"'''")) for x in physical[:int(number)]):
                        expected=dict(line=int(number),before=original,after=original[:len(original)-len(original.lstrip())]+line.strip())
            assert expected==step["edit"]
            count["decoded_edit_choices"]+=1;keys.add(step["edit_call"])
        p=first["chosen"]
        if p:
            changed,status=grader.apply(content(p).decode("utf8"),first["edit"])
            regenerated=observations(p,changed,cohort.issue(q))
            assert regenerated==r["events"] and status==first["applied"]
            count["observation_pairs"]+=len(regenerated)
        for i in r["events"]:
            for stage in ("before","after"):
                o=i[stage]
                logic[stage+"_match"]+=o["match"]
                logic[stage+"_"+o["kind"]]+=1
    assert keys==set(calls) and len(keys)==90
    return dict(counters=count,public=logic,physical_keys=len(keys))
if __name__=="__main__":
    r=replay();save(HERE/"public_replay.json",r);print(r)
