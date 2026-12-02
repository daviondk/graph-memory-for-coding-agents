# First-read memory and held-out navigation replay

Download [the offline demo](first-read-memory.zip), extract the five files into one directory and run `python -B serve.py` there. Open the loopback address printed by the server. Python 3.10+ and a browser suffice. The ZIP is 441,113 bytes, SHA-256 `a99c085d29875d154235a04328ed6aa3c61e91d26061897f52e5d737bde617ce`.

The first screen replays 87 BugsJS issues from a read-only SQLite database. Choose **Target outside top 20** and withdraw the import to see how an actual candidate rank changes. **Replay agent navigation** opens a second screen with the 179 earlier SWE-agent transitions and the 175 transitions on different, held-out issues. The initial setting shows the held-out panel and prioritizes recent search before filling the remaining slots with observed imports.

| Navigation setting | Earlier panel Hit@3 | Held-out panel Hit@3 |
|---|---:|---:|
| Baseline | 72/179 | 90/175 |
| Observed imports | 78/179 | 86/175 |
| Recent search | 94/179 | 105/175 |
| Recent search followed by observed imports | 99/179 | 101/175 |
| Recent search followed by rank-matched placebo | 95/179 | 104/175 |
| Retained search followed by observed imports | 101/179 | 101/175 |

Select **Import displaces the next open** on the held-out panel. For Django issue 10973, GPT-4's next open at step 3 is `django/db/backends/postgresql/client.py`. Reveal the next open and change Import evidence from **Observed imports** to **Off**. The target moves from rank 4 to rank 2. Predicted paths always precede the reveal. Every score in the navigation interface is recomputed from per-transition ranks.

The expandable counterfactual example uses a saved forecast from Astropy issue 14369, after the window at step 8 and immediately before possible action 12. The output shows original baseline positions. With search turned off, the complete records reproduce the imports-only top three [1, 9, 14]. Keeping just enough evidence for the original combined answer gives [1, 2, 3]. Switch the replay query to **Both signals** to see that the shorter record reproduces the original combined answer. These are ranks within a forecast. The stored-record example does not require the next action to be an observed open.

**Validation.** Inside an independently extracted copy, Chrome rendered the first five paths and checked the revealed target and its rank for every combination of three search modes and three import modes on all 354 transitions. All 3,186 checks matched full-pool computations. The two viewports were 1,430 and 390 CSS pixels wide. All HTTP requests stayed on loopback. [Browser findings](qa.json), [held-out evaluation](../unseen/REPORT_RU.md).

The build uses sealed rankings, base-commit path catalogs, archived path names, the timeline measurements and projection results. To reproduce the browser artifact from these project sources and path caches, run `python build.py --verify`, `python package.py --verify` and `python check_ui.py --verify` in this directory. The last command requires Playwright and Chrome. To audit the small set of public paths outside the base trees, use `python names.py --verify` with public archive access. For offline use, the downloadable ZIP contains everything needed apart from Python and a browser.
