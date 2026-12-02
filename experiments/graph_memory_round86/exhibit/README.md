# Search provenance — archive explorer

Extract [the standalone ZIP](archive-explorer.zip) and run `python -B serve.py` from its directory. Open the printed localhost address. On Windows, `py -B serve.py` also works. The exhibit uses Python 3.10+ and its standard SQLite and zlib modules. No site packages or internet connection are required. `python -B serve.py --check` replays the guided examples without a browser.

Select any of 99 recorded Cursor / Composer 2.5 sessions from spring SWE-rebench run 4 and any of their 1,121 eligible file opens. Each control rebuilds the exact prefix. Choose a 32- or 128-byte allowance above the same growing base, one of three placement methods, whether to transmit the source predicate and the response format. The comparison recalculates both plans against SQLite and checks the ordered source IDs and every original file position. Expand the receipt to inspect executed SQL, database BLOBs, actual application request and reply hex. File aliases are stable within each session and have expandable 52-bit IDs.

| Guided comparison | What changes at the same native Read |
|---|---|
| Filter redundant rows | Session 01, step 23. The dictionary already holds matching sources S1 and S2. Sending an include predicate for S0 reduces canonical request plus reply from 258 to 131 bytes. |
| Avoid a lookup | First qualifying session and open in sorted order, step 34. At the same 32-byte allowance the hybrid proves the complete answer locally. The dictionary sends 52 bytes and returns the same S0. |
| Reuse known rows | Session 01, step 23. The encoder reconstructs omitted S1 and S2 from the archive and the decoder obtains them from client state. The independent reply control uses 111 bytes; the shared dictionary and a strong DEFLATE/relative-row menu both use 96. Including the same request gives 122 versus 107 bytes. |

All source bodies are canonical ordered rows in the same SQLite archive. The canonical response applies its predicate inside SQL. The alternative response encoders read all matching rows from SQLite to construct shared side information, filter the transmitted rows and decode an exact frame at the client. This may read more BLOB bytes on the server while sending fewer bytes to the client. “Standard” tries raw DEFLATE layouts with optional preset dictionaries, a relative-row code and four simple fallback formats. “Combined” adds the receiver word dictionary. The byte counts cover the observed read request and reply. The UI's HTTP traffic, local computations, archive inserts, and physical network headers use other accounting.

The archive contains the full sanitized R86 run-4 input. The three guided opens are the earliest in session ID and native step order that exhibit each specified contrast. They are illustrative; corpus-wide aggregates are in the [placement experiment](../external/REPORT_RU.md), [predicate study](../pushdown/PROTOCOL_RU.md), [receiver-side experiment](../sideinfo/PROTOCOL_RU.md) and [raw public corpus metadata](https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard-trajectories/blob/ed7fa382d5a6bbdd1524a0fde184f76fc88982e8/README.md).

## Reproduce from a full checkout

Run these commands in the exhibit directory.

```text
python -B vendor.py --verify
python -B fixtures.py --verify
python -B verify_panel.py
python -B package.py --verify
python -B browser_check.py
```

The runtime contains the prior production placement code and original query and codec functions from R86. The full-panel verifier compares all 20,178 open/plan replay results against independently archived session metrics and checks each ordered answer against a prefix scan. The package check extracts a new ZIP and exercises it using Python with site packages disabled. The optional browser checker exercises both screen sizes, guided cases, all controls and a deep link with Playwright and Edge. `browser_check.py --preview path.png` saves the live desktop context example. [Screenshot from the running exhibit](snapshot.webp)
