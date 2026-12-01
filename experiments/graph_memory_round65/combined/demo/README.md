# SWE-agent navigation replay

Open [navigation.html](navigation.html) directly in a browser. The page contains all 179 observed changes of file, their public repository paths, and the data needed to update the rankings offline. It also works when served at `/navigation`. The return link to the BugsJS demo appears when served over HTTP or HTTPS.

Select a transition or one of the three examples. **Search since read** promotes up to two eligible results from searches completed since entry into the current file. **Imports from first read** promotes visible imports resolved to files in the exact base revision. With both enabled, search results take priority and a duplicate occupies one slot. The baseline protects all previously visited alternatives, with a minimum of one protected position when a candidate exists. The page shows the top eight, highlights the top three and can reveal the target's full-list rank. The source window and the observed open use zero-based steps in the original SWE-agent trajectory.

| Selected inputs | Hit@3 |
|---|---:|
| Baseline | 72/179 |
| Search | 94/179 |
| Imports | 78/179 |
| Search and imports | 99/179 |

Five transitions hit the top three with imports and with the combined method while search alone misses. Twenty-one show the converse. On this panel every top-three success of the combination is also a success for at least one individual signal. The third example shows a real target moving down outside the top three. Aggregate results include every transition in the fixed set.

## Rebuild and verify

- `python -B build.py` combines the released [grades and predictions](../), the [sealed navigation inputs](../../navigation/replication/), and paths from the verified base catalogs. The default local path catalog is `D:/CodexResearch/x20-r65-navigation/replication`. Use `--cache DIR` to specify another location with the same files. This command checks each full candidate permutation and grade, writes the self-contained page, and exports an independent compact browser check fixture.
- `python -B check_ui.py` runs Playwright and installed Chrome against the page opened via `file://`. It checks all four signal settings for all 179 transitions, including each full-list target rank and the five files rendered in the table. It also checks hiding and revealing the target, previous/next navigation, preset selection, desktop and mobile sizing, and network requests. Use `--channel msedge` to run with Edge. [Recorded QA](qa.json).
