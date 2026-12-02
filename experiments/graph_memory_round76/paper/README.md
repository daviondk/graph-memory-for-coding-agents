# Which Searches Explain a File's Rank?

Four-page English manuscript for the IEEE ICDE Demonstrations Track, including references. The accompanying archive lets visitors replay an exact rank in SQLite. An offline exhibit adds a cost-sensitive review of the groups and mentions required to explain a change. The manuscript retains the shortest-witness measurements and introduces a separately verified weighted experiment. [Paper](paper.pdf) · [Captioned 61-second walkthrough](../video/walkthrough.mp4) · [LaTeX](paper.tex) · [Interactive cost exhibit](../scale/demo/) · [SQLite exhibit](../../graph_memory_round75/exhibit/) · [Experiment](../scale/REPORT_RU.md) · [Conference call](https://icde2027.github.io/cf-demonstrations.html)

## Build and verification

Use Tectonic with the IEEEtran and TeX Gyre resources cached, Python with PyMuPDF and Pillow, and Poppler for rendering. From this directory in a full checkout:

```powershell
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --render --verify
```

The LaTeX source reads the archived SQLite screenshot from the R75 paper. The second figure is a capture from the offline price explorer. To refresh it with Playwright, run `python -B capture.py`; local browser/font versions can change the pixels. The verifier reuses the previous audit of raw measurements, recomputes the new counts from individual file queries, independently replays the eight successful F09 masks, checks the cost break point and records PDF page, figure and hyperlink checks. Four rendered pages were inspected. The TeX build produced underfull box warnings on the two-column layout, with all text and figures within the margins. [Verification receipt](verification.json)

## Before submission

Human authors need to confirm the attribution, names and affiliations, replace the draft author block and PDF metadata, and review the GenAI disclosure. The call requests original work and disclosures consistent with the relevant ICDE policy. The empirical claim concerns retrieval provenance in archived searches. It covers the amount of evidence to inspect; actual human review time and end-to-end software task outcomes require separate measurements. The demonstrated largest saving is 17 file mentions; the aggregate change on attainable cases is 1.16%. [Conference call](https://icde2027.github.io/cf-demonstrations.html) · [GenAI disclosure guidelines](https://icde2027.github.io/cf-research-papers.html)
