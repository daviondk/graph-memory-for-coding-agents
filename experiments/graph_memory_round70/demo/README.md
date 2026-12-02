# Which files can win when searches are pinned?

Open [the standalone HTML](pinned-reachability.html) in a browser. The file embeds four anonymized search-history panels and computes both attainable rank bounds locally. It accepts any subset of the current window as mandatory evidence and any episode-local candidate. No server, network connection or model is required. [Desktop preview](preview.png)

## What to try

1. **An earlier search admits F1.** E73 must stay. With **Use E52**, E52 and E73 are kept and F1 ranks second. With **Use E70**, adding the later F1 mention gives rank seven. **Replay worst** gives rank fifteen while present. **Replay absence** keeps E73 alone. Pin E70 as well and the file can no longer enter the top three. In the initial setting, selecting F6 gives guaranteed rank one even in its worst case. [Source example](../boundary/example.json)
2. **Pinning a tie changes the winner.** E106 contains F11, F12, F13. E109 lists the same files in reverse. When E109 is pinned, every admissible replay places F11 third. **Clear pins** and **Use E106** to place F11 first. The displayed ordering updates after every intervention.
3. **A top-three file falls to eighth.** E52 and E61 are pinned. A replay of those two places F1 third. **Replay worst** retains E70 and E73 as well, moving F1 to eighth. A pinned occurrence makes F1's presence necessary, but its top-three position is only possible. [Source example](../necessary/results.json)

Use the dataset, endpoint and window controls to explore other cases. **Pin** locks an event into every replay and recomputes the extrema. **Retain** edits the current replay for optional events. A row gives the minimum and maximum ranks for one specific latest surviving mention of the selected file. Applying a witness shows all currently retained events, the ordered top-k and the candidate's actual rank. The replay separates strictly higher scores from ties that precede the target. File identities are stable inside each episode.

## How the bounds are computed

For candidate p, fix a feasible latest supporting event j. For its best witness retain the pins and all supporting events through j. For its worst witness retain the pins, j and every optional event that omits p. Later pinned mentions of p rule out an earlier j. Compare all feasible j for the best and worst ranks conditional on presence. If no required event contains p, a separate mask omits it. The status is **Guaranteed** if every legal mask contains p in the first k, **Possible** if some but not all do, and **Unreachable** otherwise. The result uses strictly positive, source-uniform votes, then the newest retained mention, then the position within that search. [Rank implementation](rank.js) · [Derivation and external checks](../necessary/ranges.py)

The four panels include 139 SWEContextBench, 73 SWE-agent and 16 + 18 MiMo episodes with accepted searches. Their maximum observed window lengths are nine, four, seven and two respectively. Independent Node code uses BigInt scores, explicitly sorts every retained-event mask and exhausts all combinations of required and optional events. On the embedded banks it checked 817 windows, 9,300 pin sets, 148,767 legal pairs of pin and replay masks, 306,762 per-latest-event minimum/maximum pairs and 1,526,390 membership classifications across k=1…5. These counts reuse the same observed windows under different interventions. Browser interactions were checked offline in Chromium at desktop and mobile widths. [Independent enumeration](enumeration.json) · [Browser receipt](browser.json)

```text
python -B build.py --verify
node check.js --verify
python -B check_ui.py --verify
```

Rebuilding uses the four checked-in R69 event banks. The native browser check requires the Playwright Python package and an installed Chrome browser. The proof and interface explain what a stored ranking can produce under interventions on its evidence. No future agent action is an input.
