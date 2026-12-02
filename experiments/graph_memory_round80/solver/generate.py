"""Reproduce the two patch attempts and the readout of their action history."""
import ast
from collections import defaultdict
import difflib
import itertools
import json
from pathlib import Path
import re
import sys
import tempfile

from common import EXP, HERE, TASKS, h, inventory, load, menu, save
from public import execute

sys.path.insert(0, str(EXP / "graph_memory_round69/solver"))
import run69

rt = run69.runtime
rt.SEED = 800613
LOCATE = ("Act as a Python maintainer. Select the numbered definitions you need to inspect to implement the issue. "
          "Return three comma-separated numbers from the index. Put the best edit location first, then helpers or alternatives. "
          "A star means the function was called in the current task's public example.")
LOC_RULE = r'root ::= num "," num "," num' + '\n' + r'num ::= [1-9] [0-9]?'
EDIT = ("Implement the Python issue on the numbered ORIGINAL source. Return an exact JSON array of 1-3 edits. "
        'Each edit has slot A/B/C, first and last inclusive physical line, and lines (a JSON array of complete replacement '
        'lines including all original Python indentation). You can insert a full new method by replacing a shown line with '
        'itself plus new lines, preserving class indentation. You can edit more than one shown definition. '
        'Use ordinary project APIs and keep existing behavior. Avoid any new imports or external operations. '
        'Return [] only if you cannot propose any valid source change. No explanations.')
PATCH_RULE = r'''root ::= "[]" | "[" edit ("," edit)? ("," edit)? "]"
edit ::= "{\"slot\":" slot ",\"first\":" num ",\"last\":" num ",\"lines\":[" (str ("," str)*)? "]}"
slot ::= "\"A\"" | "\"B\"" | "\"C\""
num ::= [1-9] [0-9]*
str ::= "\"" ([^"\\\x00-\x1F] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F]))* "\""'''
READ = ("You are selecting the exact repository version to deliver for the issue. Compare the candidate changes and "
        "the stored results from public examples. Consider regressions, issue coverage and incomplete public checks. "
        "Choose the strongest candidate. A run tag on a result, when present, belongs to the candidate with the same tag. "
        "Respond only A, B, or C.")
READ_RULE = r'root ::= "A" | "B" | "C"'
ARMS = ("JOIN", "LOG", "BAG")
NAMES = ("base", "first", "second")

def clipped(text, size):
    if len(text) <= size:
        return text
    half = max(0, (size - 25) // 2)
    return text[:half] + "\n[... excerpt omitted ...]\n" + text[-half:] if half else "(excerpt omitted)"

def checks(row):
    return ", ".join(name + (" PASS" if ok else " FAIL") for name, ok in row["checks"])

def summarize(diff):
    if not diff:
        return "(unmodified source)"
    return "\n".join(line for line in diff.splitlines() if line.startswith(("+", "-", "@@")))

def call(system, options, budget, limit, rule, calls):
    for txt, meta in options:
        a, b = rt.render(system, txt)
        if len(a) + len(b) <= budget:
            break
    else:
        raise ValueError(f"No representation fits {budget} tokens")
    blank = rt.local.token(" ", False)
    assert len(blank) == 1
    seq = a + blank * (budget - len(a) - len(b)) + b
    key = rt.prev.encode(seq)
    if key not in calls:
        r = rt.call(seq, rule, limit)
        assert not r["transport_errors"] and r["token_sha"] == key
        calls[key] = dict(system=system, user=txt, unpadded=len(a)+len(b), budget=budget, limit=limit,
                          grammar=rule, **r)
    return key, calls[key]["text"], meta

def locate_options(issue, keys, hit, history):
    for count in (80, 64, 52, 42, 32, 24, 16, 8):
        names = [f'{i}. {key} {"*" if key in hit else ""}' for i, key in enumerate(keys[:count], 1)]
        yield issue + "\n\n" + history + "\n\nDefinition index:\n" + "\n".join(names), keys[:count]

def edit_options(issue, selected, defs, sources, history):
    for quota in (90, 66, 50, 38, 28, 20, 14, 10, 6, 2):
        parts, shown = [issue, history], {}
        for letter, key in zip("ABC", selected):
            d = defs[key]
            nums = [n for n in range(d["start"], d["end"]+1) if n not in d["doc"]]
            if len(nums) > quota:
                nums = nums[:(quota+1)//2] + nums[-(quota//2):]
            shown[letter] = dict(key=key, path=d["path"], nums=nums)
            parts.append("Slot " + letter + " " + key + "\n" +
                         "\n".join(f'{n}: {sources[d["path"]][n-1]}' for n in nums))
        yield "\n\n".join(parts), shown

def decode(sources, visible, answer):
    danger = re.compile(r'\b(?:exec|eval|compile|__import__|open|breakpoint|subprocess|ctypes|globals|locals|builtins|socket|shutil)\s*[.(]|^\s*(?:from\s|import\s)')
    try:
        edits = json.loads(answer)
        if not isinstance(edits, list) or len(edits)>3:
            return "", "format"
        by_path = defaultdict(list)
        for edit in edits:
            entry = visible[edit["slot"]]
            lo, hi, new = edit["first"], edit["last"], edit["lines"]
            if not (type(lo) is type(hi) is int and 0 < lo <= hi and hi-lo <= len(entry["nums"])
                    and set(range(lo,hi+1)) <= set(entry["nums"])):
                return "", "unshown-range"
            if not isinstance(new, list) or any(type(v) is not str for v in new):
                return "", "format"
            lines = [line for value in new for line in value.split("\n")]
            if len(lines)>180 or any(danger.search(line) or len(line)>500 or "\r" in line for line in lines):
                return "", "disallowed"
            by_path[entry["path"]].append((lo,hi,lines))
        diffs = []
        for path, replacement in sorted(by_path.items()):
            orig = [line+"\n" for line in sources[path]]
            updated = list(orig)
            edge = len(orig)+1
            for lo,hi,lines in sorted(replacement, reverse=True):
                if hi >= edge:
                    return "", "overlap"
                updated[lo-1:hi] = [line+"\n" for line in lines]
                edge = lo
            ast.parse("".join(updated))
            diffs.extend(difflib.unified_diff(orig,updated,"a/"+path,"b/"+path))
        diff = "".join(diffs)
        return diff, "admitted" if diff else "unchanged"
    except (KeyError, ValueError, SyntaxError, TypeError):
        return "", "invalid"

def attempt(iid, name, prior, row, sources, defs, shared, calls):
    history = "Observed clean source public check: " + checks(shared["base"])
    query = row["issue"]
    if prior:
        names = ", ".join(prior["selected"])
        history += ("\nPrevious attempt inspected " + names + ". Its observed public check: " +
                    checks(shared["first"]) + ". Its proposed diff: " + clipped(summarize(prior["patch"]), 1200) +
                    "\nRepair the missing behavior or provide an alternative robust implementation on the original code.")
        query += "\n" + names
    ranking, hit = menu(defs, sources, query, shared["base"]["covered"])
    first, answer, candidates = call(LOCATE, locate_options(row["issue"], ranking, hit, history),
                                     2300, 24, LOC_RULE, calls)
    ranked = [candidates[int(x)-1] for x in answer.split(",") if x.isdigit() and 0<int(x)<=len(candidates)]
    selected = list(dict.fromkeys(ranked+candidates))[:3]
    second, answer, shown = call(EDIT, edit_options(row["issue"],selected,defs,sources,history),
                                 2400,640,PATCH_RULE,calls)
    diff, status = decode(sources, shown, answer)
    return dict(name=name, locate=first, edit=second, shown=shown, selected=selected, patch=diff, status=status)

def read_text(iid, issue, permutation, patches, observations, arm, quota):
    label = dict(zip("ABC",permutation))
    salt = iid + ":80:" + ",".join(permutation)
    run_order = sorted(label, key=lambda a:h(salt+":run:"+a))
    tags = {a:"r"+str(i) for i,a in enumerate(run_order,1)}
    outcome_order = sorted(label, key=lambda a:h(salt+":show:"+a))
    entries = [f'{a}. {clipped(summarize(patches[n]),quota)}' for a,n in label.items()]
    reports = {a:checks(observations[n]) for a,n in label.items()}
    if arm == "JOIN":
        journal = [f'{a} -> {tags[a]} -> {reports[a]}' for a in outcome_order]
    else:
        journal = [f'{a} -> {tags[a]}' for a in "ABC"]
        if arm == "LOG":
            journal += [f'{tags[a]} -> {reports[a]}' for a in outcome_order]
        else:
            journal += sorted(reports.values())
    return issue+"\n\nCandidate changes:\n"+"\n".join(entries)+"\n\nExecution records:\n"+"\n".join(journal)

def readout(iid, issue, patches, observations, calls):
    predictions = []
    for order in itertools.permutations(NAMES):
        for quota in (2800,2200,1600,1000,600,300,120):
            entries = {arm:read_text(iid,issue,order,patches,observations,arm,quota) for arm in ARMS}
            if all(sum(map(len,rt.render(READ,txt)))<=2400 for txt in entries.values()):
                break
        runs = {}
        for arm in sorted(ARMS,key=lambda a:h(iid+str(order)+a)):
            key, answer, _ = call(READ, [(entries[arm],None)],2400,4,READ_RULE,calls)
            assert answer in "ABC" and len(answer)==1
            runs[arm] = dict(call=key, label=answer, candidate=order["ABC".index(answer)])
        pick = max(range(3),key=lambda j:sum(ok for _,ok in observations[order[j]]["checks"]))
        predictions.append(dict(order=order,quota=quota,arms=runs,mechanical=order[pick]))
    return predictions

def run():
    assert not (HERE/"prediction-seal.json").exists(), "Already sealed"
    baselines = load("open-base.json.gz")
    calls, traces = {}, {}
    with tempfile.TemporaryDirectory() as temp:
        rt.local.HERE = Path(temp)
        with rt.local.local() as hw:
            save("hardware.json", hw)
            for iid in sorted(TASKS):
                sources, hashes, defs = inventory(iid)
                observations = {"base":baselines[iid]}
                issue = TASKS[iid]["issue"].read_text("utf8")
                row = dict(base=TASKS[iid]["base"], modules=hashes, issue=issue, issue_sha=h(issue))
                attempts = {}
                for name in NAMES[1:]:
                    rec = attempt(iid,name,attempts.get("first"),row,sources,defs,observations,calls)
                    attempts[name] = rec
                    seen = next((v for v in observations.values() if v["patch_sha"]==h(rec["patch"])),None)
                    observations[name] = seen or execute(iid,hashes,rec["patch"])
                    print(iid,name,rec["status"],len(rec["patch"]),checks(observations[name]),flush=True)
                patches = {"base":""} | {k:v["patch"] for k,v in attempts.items()}
                pred = readout(iid,issue,patches,observations,calls)
                traces[iid] = dict(**row,attempts=attempts,observations=observations,predictions=pred)
                save("calls.json.gz",calls)
                save("trajectories.json.gz",traces)
                print(iid,"choices complete",flush=True)
    names = ("PROTOCOL_RU.md","probes.py","common.py","public.py","generate.py","grade.py","verify.py",
             "hardware.json","open-base.json.gz","trajectories.json.gz","calls.json.gz")
    save("prediction-seal.json",{n:h((HERE/n).read_bytes()) for n in names})

if __name__=="__main__":
    run()
