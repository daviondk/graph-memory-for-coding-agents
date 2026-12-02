# What Did the First File Reveal? Replaying Graph Memory for Coding Agents

[Four-page working manuscript](paper.pdf) · [LaTeX source](paper.tex) · [Interactive demonstration](../demo/README.md)

A visitor can remove one observed import, follow its historical evidence, or replay a recorded agent step under different search and import settings. On 179 earlier transitions, adding imports to recent searches raised next-file Hit@3 from 94 to 99. On 175 transitions from held-out issues in seven previously represented repositories, it lowered hits from 105 to 101. In all four losses there was no eligible search proposal and the import displaced a correct base candidate. The earlier and held-out search-only counts both exceed their respective base counts. The two endpoints in the paper distinguish file localization against a cleaned benchmark fix from prediction of an observed navigation action. [First-file study](../../graph_memory_round65/issue_read/REPORT_RU.md) · [Earlier navigation experiment](../../graph_memory_round65/combined/REPORT_RU.md) · [Held-out protocol](../unseen/PROTOCOL_RU.md) · [Held-out results](../unseen/results.json)

The temporal SQLite experiment verified that 300 versions reconstruct all 2,481 decision points in 107 held-out trajectories. Its version table used 16,384 bytes compared with 73,728 for per-step snapshots. The file catalogs and full trajectories are separate shared inputs. Both plans had similar warm sequential replay times. Retaining enough links for the ordered top three under all four channel settings reduced stored link references from 489 to 381. Encoding was slower and the files occupied the same number of SQLite pages. A representation built for both channels enabled lost the correct answer when switching off search on 14 steps. [Channel ablation measurements](../projection/results.json.gz) [Storage protocol](../timeline/PROTOCOL_RU.md) · [Measurements](../timeline/results.json) · [Original candidate lookup timings](../../graph_memory_round65/storage/REPORT_RU.md)

## Reproduction

The figure inputs are included. From this directory in a full checkout, use:

```powershell
$env:SOURCE_DATE_EPOCH='1'
tectonic --only-cached paper.tex
python -B verify.py --verify
```

An initial build on a machine without a TeX cache can run `tectonic paper.tex`. The two figure assets can be rebuilt with `python -B figures.py`. This uses ReportLab, Playwright and Edge to capture an actual import withdrawal from the original BugsJS viewer. Structural verification uses PyMuPDF and compares the paper's tables, numerical contrasts and UI examples with results elsewhere in this checkout. `python -B verify.py --verify --links` checks the pinned public demonstration package and the eleven primary bibliographic records. A changed TeX or browser installation can produce a different PDF hash. [Local audit](verification.json) · [Reference checks](links.json)

## ICDE demonstration track

The call requests an English IEEE-format PDF with at most four pages including references. The demonstration must explain the motivation, architecture, novelty and what visitors actually do. The optional video is strongly encouraged and has a five-minute, 50 MB limit. The deadline is December 7, 2026, 11:59 pm Anywhere on Earth. This working draft reserves space for the authors and affiliations and includes an AI assistance disclosure. No submission has been made. [Demonstration call](https://icde2027.github.io/cf-demonstrations.html) · [AI disclosure guidance](https://icde2027.github.io/cf-research-papers.html)
