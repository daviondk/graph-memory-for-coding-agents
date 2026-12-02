# Position archive

Run `python -B serve.py` from this directory and open [the local exhibit](http://127.0.0.1:8840/). The server binds to loopback. Python's standard library and the repository's [tag codec](../codec/tagcodec.py) suffice. The page makes all requests locally.

Choose **Archived Cursor search** and **Exact hit** to inspect the observed Read of F32 at step 96. The 26-byte XOR, Fixed 5 and Adaptive sketches each recover the five addresses with a one-byte SQLite reply. Partial word uses a six-byte reply. **Local miss** is the observed Read of F33 at step 112. Its tags eliminate every candidate, so the three tag methods issue zero SELECTs. Ordinary XOR asks SQLite and receives no row. **Tag false positive** flips bit 48 of the F32 query. The matching candidates are visible, and the archive correctly returns no row.

The archived group comes from source 12 of held-out Cursor run 1. Its historical file IDs are mapped into 52-bit words with the R84 source-keyed hash. The false positive and the alternate five-way tag collision are explicitly constructed. Switching source changes Adaptive's tag depth from eight bits to five. A custom hexadecimal query accepts any value from zero to `0xfffffffffffff`. Choose **Inspect method** to view the candidate positions, full ordered result, actual 26-byte sketch and SQL reply. [Archived record and events](../../graph_memory_round83/exhibit/source.json) · [Codec contract and byte model](../codec/PROTOCOL.md)

The SELECT count comes from the SQLite trace and the BLOB length from the returned bytes. The exchange estimate adds an eight-byte source, seven-byte query and one-byte status per SELECT. The web server's own HTTP traffic is outside the model. The display compares a single lookup on each of four independent in-memory SQLite posting tables.

![Archived local miss with four methods](preview.webp)

Run `python -B check.py --verify` to validate the original source, the six preset HTTP receipts and 2,136 direct target/method comparisons. `python -B check.py --browser` additionally exercises the selector, all presets, method inspector and custom query on desktop and mobile layouts in headless Edge. The browser check needs Playwright and Edge. The option `--channel ""` selects bundled Chromium. An optional `--capture preview.webp` requires Pillow.

