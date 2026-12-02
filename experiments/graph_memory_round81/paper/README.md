# Which Searches Must Stay?

Four-page English working manuscript for the ICDE 2027 Demonstrations track. The exhibit computes which search groups must be retained for every compatible history to preserve the same leader, the same three files, or their exact order. The paper includes a diagram computed from SQLite and an English browser capture of a real counterexample. [Manuscript PDF](paper.pdf) · [LaTeX source](paper.tex) · [Interactive exhibit at the cited revision](https://github.com/daviondk/graph-memory-for-coding-agents/tree/dd0c1994bfc51d0fee62d9fefb52ac1a2719870f/experiments/graph_memory_round81/exhibit)

[Watch the English demonstration, 35 seconds](../video/walkthrough.mp4). Both examples in the video are actual browser interactions with the SQLite archive.

## Try the two examples

From this directory, run `python -B ../exhibit/serve.py --port 8781` and open the [English exhibit](http://127.0.0.1:8781/?lang=en).

1. In **A leader can change midway**, choose **Show counterexample**. F1 leads both with the full history and with the fixed source alone. Adding only G1 to that fixed source lets F2 take first place. Choose **Protect minimum** to see how one additional mention in G0 guarantees F1 in both compatible worlds. [Open the failing world](http://127.0.0.1:8781/?id=4-0fe638809695f65ec335-4&mode=leader&price=mentions&protected=0&retained=2&lang=en)
2. Choose **Same three files, different order**. G0 and G1 cost four mentions and guarantee that the same three files survive. Change the contract to **Exact top-three order**. With G2 absent, F2 and F3 tie on 273 vote units. F3 wins the tie. Keeping G2 in the displayed world restores the order. Protecting G2 makes the order hold throughout, at 31 additional mentions. [Open the order counterexample](http://127.0.0.1:8781/?id=4-395fb137178f2bed1926-5&mode=ordered&price=mentions&protected=3&retained=3&lang=en) · [Exhibit and query API](../exhibit/README.md)

The primary archive contained 435 windows across 106 tasks. Preserving order cost an additional 0.617 file mentions per window at equal task weights, with a 95% task-bootstrap interval of [0.351, 0.928]. The repeat yielded 0.530 [0.327, 0.767]. The cheaper of two greedy methods met the exact minimum throughout all four natural panels. The measured SQL timings in the paper refer to the distinct question of how many withdrawals allow each rival to overtake the original leader. [Leader guarantees](../protect/results.json) · [Shortlist guarantees](../protect/shortlist/results.json) · [Per-rival SQL measurements](../sql/REPORT_RU.md)

## Verify or rebuild

Run `python -B build.py --verify` to check the distributed PDF against the retained-world SQL responses and archived observations. The checks cover four US Letter pages, content bounds, embedded fonts, citations, scene costs, rankings and tie tags, the diagram of four worlds, the exact screen capture, panel totals and intervals, and the per-rival measurements. The verifier needs a full checkout, Python with SQLite, PyMuPDF and Pillow.

Run `python -B build.py --build` to regenerate the PDF with Tectonic and its cached IEEEtran and TeX Gyre resources. The build draws the first figure and crops the English browser image in a temporary directory, validates the PDF, then copies the final file here. It uses Arial on Windows or DejaVu Sans on Linux. For another platform, set `PAPER_FIGURE_FONT` to an embeddable TrueType sans-serif font. Both commands work offline. [Build and verification](build.py)

## Submission status

The call requests an original English IEEE-format PDF with up to four pages, including references. Its submission deadline is December 7, 2026 at 11:59 p.m. Anywhere on Earth. The draft identifies the AI-assisted text, equations, figures, implementation and research in its acknowledgments. Human authors still need to supply their names and affiliations, verify originality and conflicts, and approve the paper before submission. [Demonstrations call](https://icde2027.github.io/cf-demonstrations.html) · [ICDE disclosure and conflict guidance](https://icde2027.github.io/cf-research-papers.html)
