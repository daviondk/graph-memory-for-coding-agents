"""Two real file-selection/edit attempts around one immutable public execution history."""
import json
from pathlib import Path
import tempfile
from design68 import HERE,MODES,cohort,content,grader,h,read,runner,save,witnesses,build
from observe import observations

local=runner.local
NUM=runner.NUM
FIX=runner.FIX
RESELECT=("Select the file to inspect for your final attempt on this Python issue. The two examples give positional arguments and expected values. "
          "The first trial was run by calling the initially selected implementation on those same examples before and after the edit. "
          "These observations are from that candidate, and do not identify the intended implementation. You can keep or change your file. "
          "Respond only with its catalog number.")
REFINE=("Make your final edit to the file just opened. The displayed source is the original unmodified file. "
        "Only one line in the entire submitted checkout can change. Return N|replacement without indentation. Existing indentation stays. "
        "If you choose to retain the first trial on the SAME file, return 0|KEEP. "
        "If the file changed, the first edit is discarded and you must supply the replacement for this new file.")
EDIT_GRAMMAR='root ::= ("0|KEEP" | [1-9] [0-9]? [0-9]? "|" [^\\r\\n]+) "\\n"?'

def json_text(x):
    return json.dumps(x,separators=(",",":"),ensure_ascii=True)

def show(events):
    if not events:return "(no retained execution record)"
    lines=[]
    for item in events:
        parts=[f"Public case {item['index']+1}"]
        for stage in ("before","after"):
            s=item[stage]
            parts.append(f"{stage} {s['kind']} {s['observed']}{' ...' if s['output_truncated'] else ''} ({'match' if s['match'] else 'mismatch'})")
        lines.append(" | ".join(parts))
    return "\n".join(lines)

def render_group(system,parts):
    encoded={m:runner.render(system,s) for m,s in parts.items()}
    w=max(len(a) for a,b in encoded.values())
    blank=local.token(" ",False)
    assert len(blank)==1
    return {m:a+blank*(w-len(a))+b for m,(a,b) in encoded.items()}

class Run:
    def __init__(self):
        self.calls={}
    def call(self,q,stage,seq,grammar,limit):
        key=h(q+"\0"+stage+"\0"+runner.prev.encode(seq))
        if key not in self.calls:
            self.calls[key]=dict(q=q,stage=stage,**runner.call(seq,grammar,limit))
        return key,self.calls[key]["text"]
    def pick(self,q,stage,seq,catalog):
        key,answer=self.call(q,stage,seq,NUM,4)
        number=int(answer) if answer.isdigit() else 0
        return key,catalog[number-1] if 1<=number<=len(catalog) else None

def source(path):
    if not path:return [],0,None
    raw,lines=runner.display_file(path)
    return lines,len(raw),h(raw)

def proposal(answer,lines):
    i,sep,txt=answer.partition("|")
    if not i.isdigit() or int(i) not in dict(lines) or not sep or not txt.strip() or "\n" in txt.strip():return None
    old=dict(lines)[int(i)]
    return dict(line=int(i),before=old,after=old[:len(old)-len(old.lstrip())]+txt.strip())

def execute(q,paths,run):
    name=q["id"]
    examples=cohort.issue(q)
    base="Reported examples [arguments, expected value]:\n"+json_text(examples)
    catalog="\n".join(f"{n}. {p}" for n,p in enumerate(paths,1))
    first=base+"\nAvailable files:\n"+catalog+"\nSelect one file by number."
    a,b=runner.render(runner.FIND,first)
    first_pick,initial=run.pick(name,"first-choice",a+b,paths)
    lines,sz,sha=source(initial)
    initial_edit=None;first_patch=None;stat="absent";proposed=None
    if initial:
        listing="\n".join(f"{k}: {line}" for k,line in lines)
        a,b=runner.render(FIX,base+f"\nOpened {initial}\n"+listing+"\nWrite one replacement.")
        first_patch,ans=run.call(name,"first-edit",a+b,runner.LINE,96)
        initial_edit=proposal(ans,lines)
        proposed,stat=grader.apply(content(initial).decode("utf8"),initial_edit)
        events=observations(initial,proposed,examples)
    else:events=[]
    common=base+f"\nFirst trial chose {initial}. Edit status {stat}. Proposed one-line change: "+json_text(initial_edit)
    picked={}; metas={}
    for m in MODES:
        retained=witnesses(events,m) if events else []
        metas[m]=[e["index"] for e in retained]
        picked[m]=common+"\nAvailable files:\n"+catalog+"\nRetained public execution observations:\n"+show(retained)
    selects=render_group(RESELECT,picked)
    file_inputs={};files={};steps={};read_info={}
    first_state=dict(chosen=initial,edit=initial_edit,applied=stat,source_bytes=sz,source_sha256=sha,choice_call=first_pick,edit_call=first_patch)
    for m in sorted(MODES,key=lambda m:h("r68-order/"+name+"/"+m)):
        choice,p=run.pick(name,"second-choice",selects[m],paths)
        lines,sz,sha=source(p)
        files[m]=(p,lines)
        read_info[m]=dict(source_bytes=sz,source_sha256=sha)
        steps[m]=dict(id=name,mode=m,chosen=p,choice_call=choice,shown=metas[m],**read_info[m])
        if p:
            grid="\n".join(f"{k}: {line}" for k,line in lines)
            file_inputs[m]=common+"\nRetained public execution observations:\n"+show([events[i] for i in metas[m]])+f"\nOpened {p}\n{grid}\nReturn your final line."
    # Equal input tokens for the final model call in all arms, even where selected file length differs.
    final_seq=render_group(REFINE,file_inputs) if file_inputs else {}
    for m in sorted(MODES,key=lambda m:h("r68-edit-order/"+name+"/"+m)):
        p,lines=files[m]
        stage=steps[m]
        if not p:
            stage.update(edit=None,edit_call=None,keep=False)
            continue
        key,ans=run.call(name,"second-edit",final_seq[m],EDIT_GRAMMAR,96)
        keep=ans=="0|KEEP" and p==initial
        edit=initial_edit if keep else proposal(ans,lines)
        stage.update(edit=edit,edit_call=key,keep=keep)
    return dict(first=first_state,events=events,arms=steps)

def main():
    roster=read(HERE/"roster.json");assert roster==build()
    assert not (HERE/"decisions.json").exists(), "Already sealed."
    flow=Run();out={}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".gpu-") as raw:
        local.HERE=Path(raw)
        with local.local() as hw:
            save(HERE/"hardware.json",hw)
            for i,q in enumerate(roster["tasks"],1):
                out[q["id"]]=execute(q,roster["candidates"],flow)
                print(i,"/",len(roster["tasks"]),"cases complete",flush=True)
    save(HERE/"decisions.json",out);save(HERE/"calls.json",flow.calls)
    files=("PROTOCOL_RU.md","design68.py","observe.py","probe.py","run68.py","grade68.py","roster.json","decisions.json","calls.json","hardware.json")
    save(HERE/"seal.json",dict(files={s:h((HERE/s).read_bytes()) for s in files},physical=len(flow.calls)))
if __name__=="__main__":
    main()
