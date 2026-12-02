# One byte, five addresses

This English exhibit runs three SQLite queries against the same anonymous, five-file search. Open a recorded file probe, inspect the actual SQLite row and BLOB, and see the complete ordered result returned to the caller. Each plan uses its own in-memory database. The XOR and literal clients each hold exactly four packed 52-bit words (26 bytes). The fused plan has no client cache.

## Run locally

From this directory, run `python -B serve.py --port 8783` with Python 3.10 or later. Open [the exhibit](http://127.0.0.1:8783/). It binds to loopback and uses only the Python standard library. All scripts and data needed to run it are in this directory. The [JSON view](http://127.0.0.1:8783/api?case=omitted) includes the SQL text, bound values, query plan, exact BLOB hex, decoded addresses and storage counts. Shareable case names are `omitted`, `retained` and `miss`.

| Selected recorded Read | XOR + ordinal | Literal omitting #0 | Fused archive | Caller |
|---|---|---|---|---|
| F8 at 103 · omitted | One row, `X'00'`, 1 B | One row, `X''`, 0 B | One row, 33 B | F8 → F13 → F32 → F29 → F19 |
| F32 at 96 · retained | One row, `X'02'`, 1 B | One row, 7 B | One row, 33 B | Same five files in order |
| F33 at 112 · miss | No row, 0 B | No row, 0 B | No row, 0 B | Empty list |

Use **Inspect the executed SELECTs and returned hex** to distinguish byte zero, an empty BLOB and a missing row. **Compare cache and index storage** accounts for the shared 33-byte archive record, the XOR index's five posting keys plus five stored ordinal bytes, the fused index's five membership keys, and the literal plan's zero postings. Measured SQLite pages include the schema. With just one source, a schema page can hold all inserted data, so its physical size can remain equal after insertion.

The status and round-trip columns use the study's disclosed framing model. A SELECT is charged an 8-byte source key and a 1-byte response status, plus a 7-byte query ID and/or 2-byte literal position as applicable. In this fixed-position demonstration the literal SQL embeds position zero; the model still charges its position field. A retained hit returns the seven bytes spanning the omitted literal, of which the first 52 bits are decoded. Archive reads, request traffic, local cache writes and index storage each have a separate accounting basis.

## Why these probes

The source is record 12 (zero-based) of held-out CursorRead1 session `81ea4630c7ee6cf51d8c`. Its native result in order was [8, 13, 32, 29, 19]. All five subsequent Reads in the fixture occurred in the archive. We selected this source because one literal-retained, one omitted and one missing file were all naturally opened against it. The historical agent opened files; the exhibit applies a retrospective provenance query to those targets. For example, the absent F33 is a genuine recorded open even though it was absent from the latest search. The trained width-five literal drops position zero. Every arm receives the same mapped 52-bit IDs.

The folded proof on the page explains why three payload bits suffice on a hit. It assumes a worst-case input drawn from the complete space of ordered, distinct 52-bit IDs and a 208-bit client sketch. SQLite stores each positive ordinal as one BLOB byte. This selected source demonstrates decoding and accounting; aggregate evaluation uses the registered workloads. [Formal proof and exhaustive test](../codec_theory/REPORT_RU.md) · [Empirical protocol](../codec/PROTOCOL.md)

## Reproduce the checks

- `python -B check.py` executes all three SQL plans for 12 probes, including every member and nearby bitwise misses, checks the independent packed-order oracle and exercises all three HTTP views and invalid inputs.
- `python -B check.py --archive` also validates the saved source and all five Read events against the hash-checked Cursor archive, and checks the trained omission against its separate project set. It replays all five Reads through the study's independent `sqlcodec.Session` implementation, comparing the decoded orders, operations, status, BLOB byte counts, logical storage and page footprints. Each layout starts from the same three-table schema.
- `python -B check.py --archive --browser` clicks all three choices, checks rendered row/byte values, raw hex, caller order, expandable sections, and overflow in real Edge at 1240×960 and 390×844. Browser verification uses Python Playwright and installed Edge. Use `--channel ""` with Playwright's installed Chromium.
- `python -B check.py --archive --browser --capture omitted.webp` regenerates the [desktop screenshot](omitted.webp). Capture additionally uses Pillow.
