# Can This File Rank Second?

Four-page English working draft for the IEEE ICDE demonstrations track. The proposed exhibit lets a visitor test whether an anonymous file can occupy a specific position after withdrawing search evidence, then replay an actual source mask. The source and digital artifact accompany the article. The author block is reserved for the authors, and the acknowledgment identifies AI assistance. [Paper](paper.pdf) · [LaTeX source](paper.tex) · [Official call and four-page limit, including references](https://icde2027.github.io/cf-demonstrations.html)

**Interactive exhibit.** Three real SWE-rebench sessions illustrate a skipped second place, a file lost by per-search truncation, and a candidate that expires when the visible history moves. The browser has separate keep and pin controls. Its position panel uses the full trace; its compact path serves exact ordered top-three queries. Figure 1 is an unaltered crop of the actual desktop screen. [Offline HTML](https://github.com/daviondk/graph-memory-for-coding-agents/blob/fb40c842/experiments/graph_memory_round72/demo/exact-position.html) · [Narrated video, 44 seconds](https://github.com/daviondk/graph-memory-for-coding-agents/blob/fb40c842/experiments/graph_memory_round72/demo/video/walkthrough.mp4) · [Browser checks](../demo/verification.json)

**Evidence.** Table I measures interior holes on 487, 435 and 451 windows. The width-seven proof concerns arbitrarily many independent optional events and a growing set of obligatory observations. For files with fixed support, comparing the inclusively minimal coalitions of one challenger supplies a constructive special case. Table II includes a fast complete varint control and the same varint codec after exact candidate filtering. The separately reported SMT benchmark answers a point query for one file. The matched path-catalog experiment describes when physical size improvements survive accounting for UTF-8 filenames. [Reduction](../slots/second.py) · [Per-window counts](../slots/summary.json) · [Minimal witnesses](../runnerup/results.json) · [SQLite and independent replay](../sql/REPORT_RU.md) · [External SMT control](../smt/REPORT_RU.md) · [Named records](../paths/results.json)

**Verification.** Use Tectonic with a cached IEEEtran bundle, Python, Pillow and PyMuPDF. The source compiles with TeX Gyre fonts. All four pages were rendered, each column and table was checked visually, all eight outgoing PDF links responded successfully, and the stored receipt binds the PDF and extracted figures to the underlying artifact files. No identity or affiliation has been assigned.

```powershell
python -B figure.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached --keep-logs paper.tex
python -B verify.py --verify --render
```

The verifier reconstructs all legal ranks in each of the three opening scenes with rational arithmetic, checks the values in both tables and the external solver comparison, compares the screenshot crop pixel by pixel, and confirms four US Letter pages with the expected links and rendered-image hashes. The local `.preview` directory contains the regenerated page images. [Verification receipt](verification.json)
