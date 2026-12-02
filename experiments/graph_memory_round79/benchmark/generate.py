"""Greedy maintenance patch generation on previously observed Python source capsules."""
import ast
import difflib
import json
from pathlib import Path
import re
import sys
import tempfile
from cards import ARMS, EXP, HERE, TASKS, build, h, read, write

sys.path.insert(0, str(EXP / "graph_memory_round69/solver"))
import run69
rt = run69.runtime
rt.SEED = 790711
BUDGET = 2400
LIMIT = 640
SYSTEM = ("Implement the Python maintenance issue using these remembered source fragments. A fragment starts with a slot, file and qualified name. "
          "Reply only with a JSON array containing up to three inclusive line replacements in one shown module. Each edit gives slot A or B, first, last "
          "and lines (complete replacement strings with original Python indentation). You can add new lines or a new method by replacing a shown line "
          "with itself plus additional lines. Every removed line must be visible in the selected slot. Keep unrelated behavior. "
          "If no supported change is possible return []. No imports, tests, external processes or explanations.")
GRAMMAR = r'''root ::= "[]" | "[" edit ("," edit)? ("," edit)? "]"
edit ::= "{\"slot\":" slot ",\"first\":" num ",\"last\":" num ",\"lines\":[" (str ("," str)*)? "]}"
slot ::= "\"A\"" | "\"B\""
num ::= [1-9] [0-9]*
str ::= "\"" ([^"\\\x00-\x1F] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F]))* "\""'''
BAD = re.compile(r"(?i)\b(?:import|open|exec|eval|compile|input|breakpoint|__import__|os|sys|socket|subprocess|ctypes|pathlib|shutil|urllib|requests|pickle|marshal|globals|locals|getattr|setattr|delattr|builtins)\b|__\w+__")

def prompt(iid, row, mode, quota):
    issue = TASKS[iid]["issue"].read_text("utf8")
    fields, shown = ["Issue:\n" + issue], {}
    for slot, key in zip("AB", row["selection"][mode]):
        r = row["selected_cards"][key]
        raw = (TASKS[iid]["src"] / r["path"]).read_bytes()
        assert h(raw) == row["modules"][r["path"]]
        source = raw.decode("utf8").splitlines()
        ids = list(range(r["start"], r["end"] + 1))
        if len(ids) > quota:
            ids = ids[:(quota+1)//2] + ids[-(quota//2):] if quota > 1 else ids[:1]
        shown[slot] = {"path":r["path"], "lines":ids, "name":r["name"]}
        fields.append(f"Slot {slot}, {r['path']}, {r['name']}:\n" + "\n".join(f"{i}: {source[i-1]}" for i in ids))
    return "\n\n".join(fields), shown

def make_patch(iid, shown, answer):
    try:
        edits = json.loads(answer)
        if not isinstance(edits, list) or len(edits) > 3:
            return "", "format"
        if not edits:
            return "", "keep"
        file, ranges, previous = None, [], 0
        for e in sorted(edits, key=lambda x:x["first"]):
            s = shown[e["slot"]]
            if file not in (None, s["path"]):
                return "", "multiple-files"
            file = s["path"]
            lo, hi, val = e["first"], e["last"], e["lines"]
            if type(lo) != int or type(hi) != int or not previous < lo <= hi or not set(range(lo,hi+1)).issubset(s["lines"]):
                return "", "unshown-range"
            if not isinstance(val, list) or any(not isinstance(v,str) or "\r" in v for v in val):
                return "", "format"
            # Normalize JSON-escaped multiline strings only, retaining the exact emitted indentation.
            val = [line for v in val for line in v.split("\n")]
            if len(val) > 200 or any(BAD.search(v) or len(v)>400 for v in val):
                return "", "rejected-source"
            previous = hi
            ranges.append((lo,hi,val))
        source = (TASKS[iid]["src"]/file).read_text("utf8").splitlines(keepends=True)
        changed = list(source)
        for lo,hi,val in reversed(ranges):
            changed[lo-1:hi] = [v+"\n" for v in val]
        ast.parse("".join(changed))
        diff = "".join(difflib.unified_diff(source,changed,fromfile="a/"+file,tofile="b/"+file))
        return diff, ("admitted" if diff else "keep")
    except (ValueError,SyntaxError,KeyError,TypeError):
        return "", "invalid-edit"

def run():
    assert not (HERE/"decision-seal.json").exists()
    pool = read("selection.json")
    assert pool == build()
    calls, decisions = {}, {}
    with tempfile.TemporaryDirectory(dir=HERE,prefix=".work-") as tmp:
        rt.local.HERE = Path(tmp)
        with rt.local.local() as hw:
            write("hardware.json", hw)
            blank = rt.local.token(" ",False)
            assert len(blank)==1
            for iid,row in sorted(pool["tasks"].items()):
                for quota in [64,48,36,26,18,12,8,4,2,1]:
                    inputs = {}
                    for arm in ARMS:
                        txt, shown = prompt(iid,row,arm,quota)
                        lead,tail = rt.render(SYSTEM,txt)
                        inputs[arm] = (txt,shown,lead,tail)
                    if all(len(x[2])+len(x[3])<=BUDGET for x in inputs.values()):
                        break
                decisions[iid] = {}
                for arm in sorted(ARMS,key=lambda a:h(iid+":"+a)):
                    txt,shown,lead,tail = inputs[arm]
                    n = len(lead)+len(tail)
                    assert n<=BUDGET
                    tokens=lead+blank*(BUDGET-n)+tail
                    key=rt.prev.encode(tokens)
                    if key not in calls:
                        result=rt.call(tokens,GRAMMAR,LIMIT)
                        assert result["token_sha"] == key and not result["transport_errors"]
                        calls[key]=result
                    diff,reason=make_patch(iid,shown,calls[key]["text"])
                    decisions[iid][arm]=dict(call=key,unpadded=n,quota=quota,visible=shown,user_sha=h(txt),
                         patch=diff,status=reason)
                    print(iid,arm,reason,calls[key]["n_output"],flush=True)
    write("decisions.json",decisions)
    write("calls.json",calls)
    files=["PROTOCOL_RU.md","cards.py","generate.py","selection.json","hardware.json","calls.json","decisions.json"]
    write("decision-seal.json",{f:h((HERE/f).read_bytes()) for f in files})

if __name__=="__main__":
    run()
