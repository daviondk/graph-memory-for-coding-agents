# Which Commit Changed the Ranking? Inspecting Graph Memory for Coding Agents

[Read the four-page IEEE-format manuscript](paper.pdf) · [LaTeX source](paper.tex) · [Run the interactive demonstration](../demo/README.md)

The paper demonstrates how the history of files changed together can reorder a coding agent’s candidates. The visitor can withdraw an individual Git commit and inspect its effect on a real ranking, then use a separate SQLite experiment to observe how associations expire and how that changes the cost of a read. Author names and affiliations remain open in this working draft. [ICDE demonstration requirements](https://icde2027.github.io/cf-demonstrations.html)

## Evidence

- The retrieval evaluation uses all 345 official Agent Retrieval Bench tasks in the CodeNib release. The archive includes per-task native and alternative rankings and a cross-check against the released scores. [Benchmark replay](../../graph_memory_round63/codenib/REPORT_RU.md)
- The rank constraint preserves the first ten candidates of the selected reference ranking. The experiment records changes at other depths and in the evidence supplied under a fixed token budget. [Depth experiment](../depth/REPORT_RU.md)
- The serving experiment compares complete SQLite calls returning the same weighted paths on the same 345 tasks for two CodeNib generators. It measures both virtual-machine instructions and elapsed time from the Python client with matched transaction boundaries. The age-window storage measurements use a separate chronological workload. The downstream pilot records executable tests on 15 functions. [Instruction counts](../serving/results.json) · [Timing protocol](../serving/timing/TRANSACTION_CONTROL.md) · [Panel times](../serving/timing/transaction/results.json) · [Storage experiment](../../graph_memory_round63/signatures/REPORT_RU.md) · [Solver pilot](../solver/REPORT_RU.md)

## Rebuild and check

Run these commands from this directory inside the repository checkout. Figure generation uses Python and ReportLab. The screenshot script starts a local demo server, opens its default ARB task in headless Microsoft Edge through Playwright and reveals the gold annotation. Existing figure files allow the manuscript to compile without starting a browser.

```powershell
python -B figures.py
python -B capture.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached paper.tex
python -B verify.py --verify
```

The cache must contain IEEEtran and the supporting TeX packages. With an empty cache, the first build can use `tectonic paper.tex`. The verification script uses PyMuPDF and the repository’s SQLite demo and experimental receipts. It checks the PDF, table entries, uncertainty intervals, commit withdrawal, SQLite event aging and downstream test totals. The saved receipt includes the PDF hash for this build; font, Tectonic and browser versions can change the bytes in an independent rebuild.

`python -B verify.py --verify --links` also checks the 11 external references and the published demonstration. The local and online checks are recorded in [verification.json](verification.json) and [links.json](links.json).
