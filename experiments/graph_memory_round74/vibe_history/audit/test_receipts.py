"""Passively audit real accepted test events, without saving output, commands, or filenames."""
from collections import Counter
from hashlib import sha256
import json
import re
import sys
from inventory import BASE, HERE
from replay import read
from small_screen import CD, FAIL, kind


def inspect():
    rows = read("all-projections.json.gz")
    manifest = {r[0].split("/")[-2]: r for r in read("manifest.json.gz")["items"]}
    examples = []
    sources = set()
    for key, row in sorted(rows.items()):
        indices = [i for i, t, _ in row.get("events", []) if t == "t"]
        if not indices:
            continue
        raw = (BASE / manifest[key][0]).read_bytes()
        assert sha256(raw).hexdigest() == row["sha"]
        obj = json.loads(raw)
        messages = obj["messages"] if isinstance(obj, dict) else obj
        sources.add(key)
        for i in indices:
            action, answer = messages[i:i+2]
            command = json.loads(action["tool_calls"][0]["function"]["arguments"])["command"].strip()
            cd = CD.match(command)
            runner = kind(cd[2] if cd else command)
            assert runner in ("go", "pytest")
            output = re.sub(r"\x1b\[[0-9;]*m", "", answer["extra"]["raw_output"])
            timed = len(re.findall(r"^ok\s+\S+\s+[0-9]+(?:\.[0-9]+)?s(?:\s.*)?$", output, re.M))
            cached = len(re.findall(r"^ok\s+\S+\s+\(cached\)(?:\s.*)?$", output, re.M))
            pytest_counts = [int(x) for x in re.findall(r"\b([1-9]\d*) passed\b", output)]
            named = len(re.findall(r"^\s*--- PASS: ", output, re.M))
            skipped = len(re.findall(r"^\s*--- SKIP: ", output, re.M))
            unavailable = "[no test files]" in output or "[no tests to run]" in output
            fail_line = bool(FAIL.search(output) or re.search(r"^\s*(?:FAIL(?:\s|$)|--- FAIL:)",output,re.M))
            examples.append(dict(source=key, message=i, runner=runner, supports_chain=bool(row["chain"]) and any(
                t == "w" and set(files) & set(row["chain"]) and pos < i for pos, t, files in row["events"]),
                go_timed_packages=timed, go_cached_packages=cached, go_named_passes=named, go_named_skips=skipped,
                any_no_test_package=unavailable, pytest_positive_count_seen=bool(pytest_counts), failed_marker=fail_line))
    count = lambda key: sum(bool(row[key]) for row in examples)
    stats=dict(accepted=len(examples),sessions=len(sources),test_kind=dict(Counter(r["runner"] for r in examples)),
               events_with_failed_marker=count("failed_marker"),events_with_any_go_cached=count("go_cached_packages"),
               events_go_cached_only=sum(r["runner"]=="go" and r["go_cached_packages"]>0 and not r["go_timed_packages"] for r in examples),
               events_with_any_go_timed=count("go_timed_packages"),events_with_go_named_pass=count("go_named_passes"),
               events_with_any_go_named_skip=count("go_named_skips"),events_with_any_no_test_package=count("any_no_test_package"),
               events_with_pytest_count=count("pytest_positive_count_seen"),
               events_supporting_chain=sum(r["supports_chain"] for r in examples))
    return {"stats":stats, "events":examples}


if __name__ == "__main__":
    result=inspect()
    target=HERE/"test-receipts.json"
    data=(json.dumps(result,sort_keys=True,indent=2)+"\n").encode()
    if "--verify" in sys.argv:
        assert target.read_bytes()==data
    else:
        target.write_bytes(data)
    print(result["stats"])
    print([x for x in result["events"] if x["supports_chain"]])
