# Which earlier searches found this file?

Replay three native file openings from one Cursor / Composer 2.5 session. The latest-source query examines the most recent completed search. The whole-history query returns every matching search in the visible prefix, including its source number and complete, ordered file list. The agent opened the files in the original trace. The archive queries are hypothetical.

Run `python -B serve.py --port 8784` from this directory and open [the local exhibit](http://127.0.0.1:8784/). The server binds to loopback. Viewing, the SQLite operations and the offline checks use Python's standard library and three included production codec modules. No network connection or original corpus is needed. Stop the server with Ctrl+C.

| Opening | Latest source | Whole history | Actual whole-history SQLite BLOB bytes |
|---|---|---|---|
| Old source only, step 16, F3 | Empty | S0 | Fused 72, UniformParts 42, Adaptive 72, PlusByte 41 |
| Multiple sources, step 14, F2 | S1 | S0 and S1, each with 11 files | Fused 144, UniformParts 84, Adaptive 144, PlusByte 82 |
| Empty result, step 12, F20 | Empty | Empty | All return zero BLOB bytes. UniformParts and PlusByte also avoid the SELECT. |

Switch the read, the scope and the physical plan. Each request executes fresh, in-memory SQLite lookups where the selected index requires them. The comparison reports executed SELECTs, returned rows and BLOB bytes. Each remote row also carries an eight-byte source number. The modeled total adds 16 bytes per executed call. These are counts of operations and data movement. The screen does not benchmark latency.

The fixture is the first eligible Cursor3 session in sorted anonymous session-ID order with three distinct openings of the displayed kinds. For the old-only and multiple cases, at least one match must come from a source with five or more files. For the empty case, the prefix must contain at least one such source. Within that session we take the earliest qualifying call for each case. Its ID is `021dc51886d5b5b5739a`. The shipped fixture contains 1,133 bytes of numeric projections and three case references, with SHA-256 `f2047b50bfd8a4d38fcbdf2017cad70a1cb82f9933c9da0451fd0d1db66cb891`. File aliases are stable within this session. Later source rows in the fixture remain outside earlier query prefixes. This purpose-selected case illustrates the operators; aggregate estimates use all eligible sessions.

`python -B serve.py --check` verifies all 24 case/scope/plan combinations against an independent literal membership-and-order oracle. In the full research checkout, `python -B serve.py --archive` also rebuilds the fixture from the frozen source and separately cross-checks each returned list, SELECT count, row count, key length and BLOB size against the research SQLite implementation. The API accepts GET requests such as [old-only match](http://127.0.0.1:8784/api?case=old&scope=history&plan=PlusByte) and [two-source match](http://127.0.0.1:8784/api?case=multiple&scope=history&plan=UniformParts).

The minimal offline package keeps `history_view/{serve.py,engine.py,fixture.json,index.html,interface.js,style.css}` and the sibling modules `general/wide.py`, `history/plans.py` and `codec/tagcodec.py` in their original relative locations.

The optional browser test `python -B front_smoke.py --channel msedge` checks all 24 states at desktop (1,200×850) and mobile (390×844) widths, including file order, exact IDs, plan costs and deep links. It requires Playwright and a Chromium browser. [Mobile capture of the old-only match](snapshot.webp)
