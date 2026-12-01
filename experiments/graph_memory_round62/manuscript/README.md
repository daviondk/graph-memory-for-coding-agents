# Selective Reads in a Co-change Graph for Coding-Agent Memory

[Four-page English working paper](paper.pdf) · [LaTeX source](paper.tex) · [Interactive viewer](../demo/index.html) · [Offline viewer and SQLite executable](../demo/candidate.zip) · [Narrated walkthrough, 74 seconds](../walkthrough/walkthrough.mp4)

The paper demonstrates how a coding-agent memory client can certify an exact top-eight result after new Git events, request only competitive file scores, and retain the new evidence. Two sequential six-repository panels provide the bandwidth measurements. The paper includes the scoped one-batch interval argument, an allocation watermark, full-map and buffered controls, two physical SQLite layouts, a measured delay intervention, historical return opportunities, and a conditional co-change prediction check.

## Evidence map

| Paper component | Reproducible evidence |
|---|---|
| Membership registered before each panel, chronological events | [First panel](../panel/REPORT_RU.md) and [confirmation](../confirmation/REPORT_RU.md) |
| Table I and savings by repository | [Point protocol](../point_refill/PROTOCOL.md), [first-panel registry](../point_refill/new-results.json), [confirmation registry](../point_refill/confirm-results.json), [additional controls](../strong_controls/PROTOCOL.md) |
| Verification of the chronological graph and archived frames | [Independent first-panel auditor](../point_audit/REPORT_RU.md) |
| Intervals, provenance and one-round guarantee | [Registered confirmation protocol](../intervals/PROTOCOL.md), [finite-domain checker](../intervals/minimality.py), [confirmation measurements](../intervals/confirm-results.json) |
| Table II and controlled delay | [Physical server comparison](../server_index/REPORT_RU.md) and [operating costs](../operating_cost/REPORT_RU.md) |
| Agent workload and conditional prediction | [Historical return replay](../observed_returns/REPORT_RU.md), [registered co-change readout](../quality/PROTOCOL_RU.md), [quality results](../quality/results.json) |
| Three worked cases and 99 scored rankings | [Demonstration instructions](../demo/README.md), [SQLite verification](../demo/verification.json) |

## Reproduction

From this directory, the following commands recreate the two vector figures, take the UI capture directly from the shipped viewer, compile the four-page paper and write a fresh evidence receipt. The figure builder uses ReportLab, Playwright and Microsoft Edge. Use IEEEtran with Tectonic and the TeX Gyre fonts. The verification script requires PyMuPDF.

```powershell
python -B figures.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached paper.tex
python -B verify.py
```

On an existing checkout, `python -B verify.py --verify` compares the checked PDF and results against the [saved receipt](verification.json). The verifier checks the table entries, project-level effects, refinement controls, backend timings, delayed RPCs, prediction metrics, ranked queries, four-page US-letter geometry, embedded fonts, linked references and local artifact paths. All four pages were rendered and inspected. The PDF and local hyperlinks work together in the repository layout.

The reference metadata was checked against primary records or the authors' institutional publication pages. These include [Zimmermann et al.](https://www.st.cs.uni-saarland.de/papers/icse2004/), [Fagin et al.](https://arxiv.org/abs/cs/0204046), [Cao and Wang](https://crypto.stanford.edu/~cao/topk.html), [Yi et al.](https://scholars.duke.edu/publication/807148), [Erlebach et al.](https://doi.org/10.4230/LIPIcs.STACS.2021.27), [SWE-agent](https://proceedings.neurips.cc/paper_files/paper/2024/hash/5a7c947568c1b1328ccc5230172e1e7c-Abstract-Conference.html) and [TAPE](https://doi.org/10.1109/ICDE65706.2026.00318).

This working copy uses anonymous author placeholders. Authorship, approval of the text and artifact distribution for submission remain decisions for the authors. The acknowledgments describe the role of OpenAI Codex. The demonstrations call specifies a four-page maximum including references and encourages a video. [Official ICDE Demonstrations call](https://icde2027.github.io/cf-demonstrations.html)
