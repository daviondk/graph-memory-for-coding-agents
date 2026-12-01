# When Can a Coding Agent Reuse Its Top Eight?

[Four-page anonymous working draft](paper.pdf) · [LaTeX source](paper.tex) · [English viewer](../frontier_cache/demo-en.html) · [Portable demonstration](../release/candidate.zip) · [English walkthrough, 58 seconds](../walkthrough/walkthrough.mp4)

The demonstration concerns an exact graph query over Git co-changes. The browser lets a visitor vary the tie priority on a recorded TOML Kit case. The portable client can execute the fallback on a read-only SQLite fixture. The paper compares actual TCP frames on four six-project panels, a fixed-depth adaptation of the materialized top-k approach, and ordinary memoization in eight recorded SWE-agent sessions.

The ICDE Demonstrations call requires an English IEEE-format PDF of up to four pages, including references. It asks for the motivation, architecture, novelty and interactive scenarios. It strongly encourages a video of up to five minutes and 50 MB. The fourth page of this working draft includes references and a disclosure of the role of OpenAI Codex. The linked local video and package belong to this version. Author identification, author approval of the text and CMT submission are outside this working draft. [Official demonstration call](https://icde2027.github.io/cf-demonstrations.html) · [Conference guidance on AI-generated content](https://icde2027.github.io/cf-research-papers.html)

## Reproduction

The LaTeX source uses IEEEtran in conference mode. The two vector figures and the recorded English UI capture are included. To rebuild figures, use Python with ReportLab and Playwright and a headless Microsoft Edge installation. The PDF checker requires PyMuPDF. Tectonic can rebuild the document from its cached IEEEtran bundle.

```powershell
python -B figures.py
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached paper.tex
python -B verify.py
```

For the released PDF, `python -B verify.py --verify` checks both printed tables against the experiment registries, four finite-domain proof counts, the historical session controls, latency medians, three example hashes, document geometry, embedding of all fonts and link targets. The six bibliographic links were checked against publication or official documentation records. All four pages were rendered separately using Poppler and inspected. [Verification manifest](verification.json)

The browser and package links embedded in the PDF use relative paths. They resolve in the repository layout. The portable archive includes a self-contained English viewer and replay client for distribution with a detached copy of the PDF.
