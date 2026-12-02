"""Post-score attribution of single-file swaps on the two Codex gold scopes."""
from collections import Counter
import sys
from sets import previous, ROOT

verify = "--verify" in sys.argv
g = previous.load(ROOT/"gold.json.gz")
p = previous.load(ROOT/"predictions.json.gz")
stats = {k:Counter() for k in ("PR_EXIST","SRC")}
for row in p:
    if row["method"] != "codex":
        continue
    kind = row["kind"]
    truth = set(g[row["id"]][kind])
    pair = row["policies"]["outcome"]["edge"]["swap"]
    if truth and pair:
        old, new = pair
        stats[kind][("hit" if old in truth else "miss")+"_to_"+("hit" if new in truth else "miss")] += 1
previous.save(ROOT/"swap-attribution.json",stats,verify)
print(stats)
