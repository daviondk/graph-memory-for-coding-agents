"""Verify the frozen public projections and reproduce all paired results without network."""
from grade_sets import evaluate
from sets import ROOT, previous, replay

if __name__ == "__main__":
    replay(True)
    evaluate(True)
    s = previous.load(ROOT/"results.json.gz")
    codex = s["systems"]["SRC"]["codex"]["arms"]
    assert s["eligible"] == {"PR_EXIST":28, "SRC":29}
    assert (codex["original"]["sums"]["TP"], codex["outcome_edge"]["sums"]["TP"]) == (191,157)
    assert len(s["systems"]["SRC"]) == 11 and sum(v["runs"] for v in s["systems"]["SRC"].values()) == 27
    assert (codex["outcome_edge"]["changes"],codex["outcome_edge"]["task_minus"]) == (36,12)
    print("OK: 11 systems, 27 archived repeats, full sets in two scopes; paired resampling reproduced.")
