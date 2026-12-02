# Exact file reachability under search withdrawal

Download and open [file-reachability.html](file-reachability.html) in a browser. The 25,799-byte file includes the complete interface, ranking code, and anonymized search receipts. It runs offline. [Desktop preview](preview.png)

**Two searches lift one file.** The default episode shows F12 fourth in E48 and third in E51. With both searches retained, F12 accumulates 1/10 + 1/8 = 9/40 and ranks first. Uncheck E48 to see it fall to third. Press *Use E48* to retain only that event and see it fall to fourth. This is a real case where inspecting only the first file of each search misses a reachable winner.

**Different files win the tie.** In the second example F12 can reach second and never first. If E106 is its latest supporting search, F11 precedes it. If E109 is latest, F13 precedes it. Select the corresponding row to verify the two answers. A proof of impossibility must allow the set of preceding files to change with the latest retained search.

Choose any episode containing an accepted search, the last available event, a suffix length from one to sixteen, a depth from one to five, and any file ID from the episode. Files without support in the selected window are marked absent. The left pane computes the best attainable rank and a witness for each possible latest supporting event. The right pane recomputes weighted scores and the current order after each manual withdrawal. File IDs denote stable episode-local addresses and the numerical weights refer to original result counts.

| Source | Episodes with an accepted search / total | Search receipts |
|---|---:|---:|
| SWEContextBench | 139 / 304 | 283 |
| MiMo first panel | 16 / 71 | 34 |
| MiMo held-out panel | 18 / 269 | 22 |

The last panel is rebuilt from the released R69 causal event bank. It uses stable IDs assigned by first occurrence within its own episode. Every panel describes observed file searches. The demo measures which recommendations are attainable under hypothetical withdrawals. Agent task success is a separate outcome. [Original search projections](../reachability/bank.py) · [Held-out evidence and extraction protocol](../external/REPORT_RU.md)

## Verification

```text
python -B build.py --verify
node check.js --verify
python -B check_ui.py --verify
```

The Node check loads the JavaScript embedded in the distributable HTML and compares it with an independent BigInt implementation. It enumerates **8,934** subsets over **691** distinct windows, covers every episode file at all five supported depths, and checks all **7,990** rows indexed by the latest supporting search. All actual windows contain at most nine events. The offline Chromium check exercises the two examples, manual withdrawal, an absent file and all three datasets at desktop and mobile widths. [Enumeration results](enumeration.json) · [Browser check](browser.json)
