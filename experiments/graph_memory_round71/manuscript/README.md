# Which Search Results Survive a Group Rollback?

Four-page English working draft for the ICDE demonstrations track. The visitor replays an actual worst-rank witness under two rules for withdrawing search evidence. The descriptive study measures how often the rules change the answer. Names and affiliations await the authors' confirmation. The acknowledgment discloses AI assistance. [Paper](paper.pdf) · [TeX source](paper.tex) · [Official demonstration call and page limit](https://icde2027.github.io/cf-demonstrations.html)

**Interactive example.** With E104 required, F4 attains ranks 1 and 8 under independent withdrawal. When E95 and E98 must switch together, its ranks are 1 and 2. Figure 1 uses a pixel-exact crop of the real browser showing the split source IDs, both intervals and the current top three. The browser has three actual sessions and allows different files and pins. [Immutable offline HTML](https://github.com/daviondk/graph-memory-for-coding-agents/blob/8071936cfcf14b1d7db1f2fd6fdcae6568de01f4/experiments/graph_memory_round71/demo/grouped-replay.html) · [Browser verification](../demo/verification.json) · [Narrated demonstration video](https://github.com/daviondk/graph-memory-for-coding-agents/blob/01c05a1b/experiments/graph_memory_round71/demo_video/walkthrough.mp4)

**Mathematical audit.** For a fixed latest mention of a file, an optional group of earlier events all supporting it can only improve its rank. Groups entirely omitting it can only worsen its rank. Enumerating partial-support groups suffices. For pairs of consecutive optional events the polynomial encoding from Exact Cover by 3-Sets uses equal original widths and two final required events. A fresh filler receives at most one vote, and the target wins all equal-score ties by appearing first in the final row. The independent audit directly reconstructs exact winner and scores from output rows on 6,263 retained subsets across four constructions. The original constructor and a separate generated-instance suite are also linked below. The unbounded-hardness claim permits both width and horizon to grow. Prior work on bundled voter control supplies the context for the claim. [Independent verifier](proof_audit.py) · [Independent results](proof-audit.json) · [Reduction and generated-instance validation](../groups/cover.py)

**Empirical scope.** With the exact same mandatory events, 283 Lite windows showed 830 versus 804 possible and 552 versus 553 guaranteed top-three incidences for independent versus grouped withdrawals. The comparable SWE-agent panel showed one lost possibility. An external SWE-rebench dispatcher-based grouping contained only singletons across two runs, making its two legal-world sets identical. A third run studied withdrawal depth under a different search-output contract. Two further runs directly replicated the between-reads grouping on 435 and 451 windows, removing 145 and 130 possibilities and adding 6 and 9 guarantees. All 59,957 independent masks and 9,967 grouped masks were checked. Raw SQLite replay and two materialized alternatives execute the same full audit with one query statement, including both snapshot regimes and physical database sizes. These experiments measure the answer arising from a recorded history and the cost of serving it. [Group comparisons](../groups/results.json) · [External grouping](../external_groups/REPORT_RU.md) · [Expanded evidence stream](../external_content/REPORT_RU.md) · [Matched SQLite control](../storage/control-results.json) · [Direct external replication](../groups_external/REPORT_RU.md)

**Rebuild and verify.** The original environment uses Tectonic with its IEEEtran bundle, Python, PyMuPDF, Pillow and requests. From this directory run

```powershell
python -B proof_audit.py --verify
python -B figure.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --verify --render
python -B verify.py --verify --links
```

The verifier reconstructs the ranks of each scene using rational arithmetic, checks the numbers of both tables against the primary data, compares the screenshot crop pixel by pixel and inspects all four US Letter pages at 918 × 1,188 pixels. The links check also matches the remote immutable HTML to its local bytes. [Verification receipt](verification.json) · [Verifier](verify.py)
