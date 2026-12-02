"""Greedy local edits. No access to the reference solution or the held-out test in this program."""
import json
import struct
import sys
import tempfile
from pathlib import Path
from design69 import HERE, MODES, digest, read, write

sys.path.insert(0, str(HERE.parents[1] / "graph_memory_round67" / "solver"))
import run as runtime

SYSTEM = ("You are maintaining a Python algorithm. The source below was used for earlier public executions. "
          "Correct the implementation to satisfy the stated behavior. Change exactly one executable source line. "
          "Output only N|replacement without indentation. N is the displayed physical line number. "
          "The harness preserves the original indentation. Use ordinary pure Python or the existing local imports. "
          "Do not repeat the signature or provide a test or explanation.")
runtime.SEED = 690317


def user_text(case, ids):
    source = "\n".join(f"{i}. {line}" for i, line in enumerate(case["source"].splitlines(), 1))
    records = []
    for i in ids:
        v = case["observations"][i]
        records.append(f"Public execution {i+1}: args {v['args']}, expected {v['expect']}, "
                       f"observed {v['kind']} {v['value']}, {'matches' if v['match'] else 'differs'}, "
                       f"lines {','.join(map(str,v['lines']))}.")
    evidence = "\n".join(records) if records else "(no stored execution)"
    return f"Required behavior:\n{case['description']}\nImplementation:\n{source}\nExecution memory:\n{evidence}\nSupply the one-line correction."


def main():
    panel = read("panel.json.gz")
    roster = read("roster.json")
    assert [r["id"] for r in panel] == roster["selected"]
    assert not (HERE / "decisions.json").exists(), "Final decisions already sealed"
    journal = HERE / "inference.partial.json"
    completed = json.loads(journal.read_text("utf-8")) if journal.exists() else {}
    with tempfile.TemporaryDirectory(dir=HERE, prefix=".llama-") as temp:
        runtime.local.HERE = Path(temp)
        try:
            with runtime.local.local() as hw:
                write("hardware.json", hw)
                blank = runtime.local.token(" ", False)
                assert len(blank) == 1
                for no, case in enumerate(panel, 1):
                    q = case["id"]
                    if q in completed:
                        continue
                    texts = {m: user_text(case, case["selected"][m]) for m in MODES}
                    pieces = {m: runtime.render(SYSTEM, text) for m, text in texts.items()}
                    width = max(len(a) for a, _ in pieces.values())
                    calls, assignment = {}, {}
                    for m in sorted(MODES, key=lambda mode: digest("R69/order/" + q + mode)):
                        head, tail = pieces[m]
                        seq = head + blank * (width - len(head)) + tail
                        key = digest(struct.pack("<" + str(len(seq)) + "I", *seq))
                        if key not in calls:
                            ans = runtime.call(seq, runtime.LINE, 96)
                            assert ans["token_sha"] == key
                            calls[key] = ans
                        assignment[m] = dict(call=key, unpadded=len(head)+len(tail),
                                             input_text_sha256=digest(texts[m]), records=case["selected"][m])
                    assert len({c["n_input"] for c in calls.values()}) == 1
                    completed[q] = dict(assignment=assignment, calls=calls)
                    tmp = journal.with_suffix(".tmp")
                    tmp.write_text(json.dumps(completed, sort_keys=True), encoding="utf-8")
                    tmp.replace(journal)
                    print(f"{no}/{len(panel)} {q} {len(calls)} independent model calls", flush=True)
        except BaseException:
            log = Path(temp) / "runtime.log"
            if log.exists():
                (HERE / "attempt-log-tail.txt").write_bytes(log.read_bytes()[-2000:])
            raise
    write("decisions.json", completed)
    journal.unlink(missing_ok=True)
    names = ("PROTOCOL_RU.md", "safe69.py", "design69.py", "run69.py", "roster.json", "panel.json.gz",
             "hardware.json", "decisions.json")
    write("decision-seal.json", {name: digest((HERE / name).read_bytes()) for name in names})


if __name__ == "__main__":
    main()
