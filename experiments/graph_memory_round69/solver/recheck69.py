"""Replay each unique candidate against the authors' original self-invoking suite verbatim."""
import ast
import argparse
import collections
import json
import re
from textwrap import indent
from urllib.request import urlopen
from design69 import URL, digest, read, write
from safe69 import literals, sandbox, validate


def execute():
    panel = read("panel.json.gz")
    model = read("decisions.json")
    official = {r["id"]:r["by_mode"] for r in read("case-results.json.gz")}
    raw = urlopen(URL,timeout=20).read()
    assert digest(raw) == read("roster.json")["raw_sha256"]
    ids = {c["id"] for c in panel}
    tests = {r["task_id"]:r["test"] for r in map(json.loads,raw.splitlines()) if r["task_id"] in ids}
    totals, failures, unique, logical, syntax = collections.Counter(), [], 0, 0, []
    prose_examples = {}
    overlap_with_novel = []
    for case in panel:
        q, fn = case["id"], case["entry"]
        test = tests[q]
        shown = set()
        for match in re.finditer(r"\b"+re.escape(fn)+r"\s*\(",case["description"]):
            for end in range(match.end(),len(case["description"])):
                if case["description"][end] != ")":
                    continue
                try:
                    node=ast.parse(case["description"][match.start():end+1],mode="eval").body
                    args=repr(tuple(ast.literal_eval(a) for a in node.args))
                except (ValueError,SyntaxError,AttributeError):
                    continue
                shown.add(args)
                break
        if shown:
            prose_examples[q]=len(shown)
        recorded={v["args"] for v in case["observations"]}
        overlap_with_novel.extend((q,x["args"]) for x in literals(test)[0] if x["args"] not in recorded and x["args"] in shown)
        last = ast.parse(test).body[-1]
        assert isinstance(last,ast.Expr) and isinstance(last.value,ast.Call)
        assert last.value.func.id == "check" and last.value.args[0].id == fn
        candidates = {"original":case["source"]}
        for arm, assoc in model[q]["assignment"].items():
            text = model[q]["calls"][assoc["call"]]["text"].strip()
            match = re.fullmatch(r"([0-9]+)\|([^\n]+)", text)
            assert match
            ln, new = int(match[1])-1,match[2].strip()
            lines = case["source"].splitlines()
            leading = re.match(r"\s*",lines[ln])[0]
            lines[ln] = leading+new
            proposed = "\n".join(lines)+"\n"
            try:
                ast.parse(proposed)
            except SyntaxError as e:
                syntax.append({"id":q,"mode":arm,"failure":type(e).__name__})
                proposed = None
            if proposed is not None:
                assert validate(proposed)
            candidates[arm] = proposed
        scores = {}
        for candidate in set(candidates.values()):
            if candidate is None:
                scores[None] = False
                continue
            unique += 1
            script = "def verbatim_suite():\n" + indent(candidate+"\n"+test+"\nreturn True\n","    ")
            # The unmodified final check(fn) in the published suite is itself responsible for grading.
            observed = sandbox(dict(source=script,entry="verbatim_suite",
                               cases=[dict(args="()",expect="True",truth=False)]))
            assert observed["status"]=="ok", (q,observed)
            result=observed["observations"][0]
            assert result["kind"] in ("value","exception","budget")
            scores[candidate]=result["match"]
        for arm,candidate in candidates.items():
            logical += 1
            ok=scores[candidate]
            totals[arm] += ok
            if ok != official[q][arm]["full"]:
                failures.append([q,arm])
    assert not failures and not overlap_with_novel
    return dict(logical_case_and_condition_checks=logical,unique_valid_program_reexecutions=unique,
                original_self_invocation_retained=True,differences=failures,full_successes=dict(totals),
                literal_calls_in_shared_description=prose_examples,shared_prose_overlaps_secondary=overlap_with_novel,
                model_syntax_errors=syntax)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    data=execute()
    if args.verify:
        assert data==read("verbatim-replay.json")
    else:
        write("verbatim-replay.json",data)
    print(data)
