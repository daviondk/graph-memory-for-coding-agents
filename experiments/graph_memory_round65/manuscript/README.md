# What Did the First File Reveal? Replaying Graph Memory for Coding Agents

[Four-page IEEE-format manuscript](paper.pdf) · [LaTeX source](paper.tex) · [Interactive demonstration](../demo/README.md)

A local SQLite replay shows which file paths become available when a coding agent first opens a source file. On all 87 BugsJS cases the full-tree graph policy ties the strongest simpler control at 30.46% Recall@5. A second workspace reconstructs the observation just before a logged agent read. It compares retained import and search evidence under a common two-position budget. The paper also reports the separate cost of serving positive path weights in SQLite. [First-read study](../issue_read/REPORT_RU.md) · [Two-channel protocol](../combined/PROTOCOL_RU.md) · [Physical plans](../storage/REPORT_RU.md) · [Transfer workload](../storage/transfer/REPORT_RU.md)

## Reproduction

From this directory inside a full checkout, run:

```powershell
python -B figures.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached paper.tex
python -B verify.py --verify
```

The two figure inputs are already present, so a PDF rebuild can start directly with Tectonic. Regenerating the first figure needs ReportLab. The second uses Playwright and local Microsoft Edge to withdraw a real import through the bundled loopback web server and capture its visible response. An initial build with an empty TeX cache can use `tectonic paper.tex`. Structural verification uses PyMuPDF. The numerical checks use the released per-query and paired experimental results.

The local verification receipt includes the PDF hash for this build. Browser and TeX versions can change the bytes of a rebuild. `python -B verify.py --verify --links` additionally validates the cited primary records and public artifact over the network. [Numerical and PDF checks](verification.json) · [Bibliographic checks](links.json)

This working draft leaves author names and affiliations open. The ICDE demonstrations track specifies a maximum of four pages including references. [Official call](https://icde2027.github.io/cf-demonstrations.html)
