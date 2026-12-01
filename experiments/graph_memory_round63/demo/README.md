# Eight changes of graph memory

This local SQLite demo shows how a coding agent can reuse Git co-change evidence. Choose a file as an anchor. The database ranks other Python files using the anchor's eight most recent changes. Moving the slider adds hypothetical edits that touch the anchor alone. Even a single-file edit advances the anchor's clock.

## Run

Extract `graph-memory-demo.zip` completely, or open this directory in the repository. Use Python 3.10+ with SQLite's JSON functions.

```text
python -B demo.py serve
```

Open the loopback address printed in the terminal, normally `http://127.0.0.1:8753/`. Use Ctrl+C to stop the server. Select `--port 0` for an automatically assigned port. The demo reads the bundled SQLite file and applies each scenario to a private in-memory copy. All assets and data load locally. A click on a commit link opens GitHub.

For a machine-readable trace with individual path IDs, scores, masks, source costs and event provenance:

```text
python -B demo.py list
python -B demo.py explain --case w3lib --advance 1
```

## One-minute walkthrough

1. Open **scrapy/w3lib**. The window ends just before the linked commit. For the anchor `tests/test_encoding.py`, an SQL join returns eight weighted events containing 53 B of file IDs. A precomputed edge map returns 24 B. Ask both layouts for the same packed positive map and both return exactly 24 B. Expand the map to inspect its bytes.
2. Select **Exponential**. The byte for each neighbor is its exact score in units of 1/128. Bits carry weights 128, 64, 32, 16, 8, 4, 2 and 1. Count uses the number of set bits instead. Both layouts reproduce every displayed file ID and exact score for either rule.
3. Move the slider to **1**. The newest row is explicitly marked as simulated. The last observed row ages out. Expand **If simulated edits are ignored**. For this anchor all eight rank/score pairs now differ under either scoring rule. Move to **8**. Every co-change score is zero. Remaining files are ranked by the same recent-file prior.
4. Switch to **hpack** and **atomicwrites**. Project selection resets the slider. The observed source payloads are 31 B versus 32 B and 6 B versus 6 B respectively. These examples were deliberately chosen after the experiment to show a reduction, increase and tie. Their frequency has no statistical interpretation.

## How to read the comparison

At zero simulated edits, each snapshot matches a previously published R63 experimental receipt. The observed prefix omits the linked query commit. The slider adds modeled transitions to that prefix. No subsequent real history or target labels are read by the serving process. Within the first-parent stream, only changed Python paths contribute. Commits changing more than 64 Python paths contribute an empty set. All commits advance the common 32-transition tie prior. Co-change age advances only when the anchor occurs within a contributing event. Both scores use prior frequency and then increasing file ID for deterministic ties.

The event representation keeps an eight-bit slot-occupancy field and references to positive event bodies in SQLite. An SQL join resolves those bodies and their weights. The edge representation keeps a packed gap-coded neighbor ID and an eight-bit membership mask for each positive neighbor. A simulated singleton shifts masks right and evicts the oldest slot, including any associated event reference. The interface compares the returned BLOB payload, rows and integer fields. A separate SQL aggregate returns the same packed positive map for both layouts. The browser excludes its own JSON, file paths and HTTP headers from these SQLite payload counters. Run the full experiment for shared state and write costs. The three-example package is a projection for selected anchors.

## Reproduce the checks in the research checkout

```text
python -B build.py --verify
python -B verify.py
python -B package.py --verify
```

The builder compares a fresh database against the bundled snapshot byte for byte. The independent audit reconstructs the Git prefixes, computes both scores with integer arithmetic, and checks all 27 HTTP states and their 108 ranked lists, including the comparison that freezes graph evidence. It matches the three original states to receipts from both physical implementations. The optional browser test uses Playwright and a locally installed browser:

```text
python -B check_ui.py --channel msedge
```

The population experiment and fixed-panel histories are in the adjacent `signatures/` and `panel/` directories of the research checkout. The four runtime files in the ZIP suffice to run the interactive and command-line demo offline.
