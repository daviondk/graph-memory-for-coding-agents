# Which Searches Can Stay?

Four-page English working manuscript for IEEE ICDE Demonstrations. Visitors select the historical searches that a coding agent should retain, inspect a minimal conflict and release a protection to recover a file's target rank. The chronological view shows what the retained index changes as each new search enters the same history. [Manuscript](paper.pdf) · [LaTeX source](paper.tex) · [Interactive exhibit](../exhibit/README.md) · [Video walkthrough](../video/walkthrough.mp4)

The conflict figure is a screenshot of the running SQLite service with the three-way conflict selected. The timing figure shows paired mean savings and within-family task bootstrap intervals for compact batch reconstruction versus the maintained index. It includes both repeated and final-only read schedules. [Conflict data and exact diagnoses](../conflicts/summary.json) · [Representation-matched timings](../incremental/ablation/summary.json) · [Related literature](../RELATED_RU.md)

## Reproduction

From a full checkout, run `python -B ../exhibit/serve.py --port 8778` here to start the local exhibit and open [the three-way conflict](http://127.0.0.1:8778/diagnose) or [the chronological replay](http://127.0.0.1:8778/stream). The PDF is already built. Source regeneration uses the following commands in this directory.

```powershell
python -B figures.py --capture http://127.0.0.1:8778/diagnose --plot
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --render
python -B verify.py --verify
```

The check requires Python, psutil, PyMuPDF and the archived inputs. It replays the cohort verifiers, reconstructs all 64 F5 withdrawal masks independently, checks the conditional conflict counts across all 83,154 choices and recomputes task p95 from the raw timing records. It compares all four pages with the saved receipt, checks font embedding and document bounds, matches every PDF link to the LaTeX source and resolves pinned GitHub paths against the local Git object database. `--online` additionally checks the HTTP destinations. Regenerating the screenshot requires Playwright, Chromium and Pillow. The chart uses ReportLab's bundled Bitstream Vera font. Rendering requires Poppler. Building the manuscript needs Tectonic with IEEEtran and the TeX Gyre fonts in its resource cache. The layout and the rendered figure may vary across software versions. [Verification receipt](verification.json)

## Scope and authorship

Six minimal triples occur in three fixed archival tasks. The paired stream experiment uses at most ten events per task and returns a minimum-cost exact-rank witness or infeasibility. The measurements cover CPU-side writes and queries from parsed events. They do not measure browser or SQLite latency, coding task resolution or human review time. The 224-query Z3 comparison in the manuscript is a separate earlier single-query experiment.

A separate replay places explanation requests at 343 actual file reads on a panel of 68 archival branches. The verifier reconstructs read visibility from the ordered events and the paired time difference per complete stream from raw timings. [Observed-read protocol and measurements](../incremental/observed/REPORT_RU.md)

The author block and PDF metadata are marked as a working draft. Human authors should supply their names and affiliations, review the scientific claims and attribution, and confirm the GenAI disclosure before submission. [ICDE Demonstrations call](https://icde2027.github.io/cf-demonstrations.html) · [ICDE GenAI guidelines](https://icde2027.github.io/cf-research-papers.html)
