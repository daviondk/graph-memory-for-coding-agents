# Selective reads in a co-change graph

Download and extract `candidate.zip`, then open `index.html`. The page works offline. Select a query, move the priority slider and inspect the resulting file IDs, scores, bytes and database work. Reset restores the recorded priority. Python 3.10+ and its standard library are sufficient for the SQLite companion.

## Three recorded snapshots

All scenarios use the R62 panel, dense schedule B, a 1 KiB serialized client cache, width 12 for a complete frontier read and eight returned files. A co-change event is an accepted Git commit with 2–64 Python paths. The snapshot precedes the commit that triggers the query. The full commit IDs are in the page and in `cases.json`. These examples were selected to illustrate three distinct outcomes.

| Case | Project and zero-based query within the measured suffix | Recorded decision |
|---|---|---|
| 1 | executablebooks/mdit-py-plugins, query 18 | Of eight touched paths, one could enter. Its exact score is six and it enters the answer. |
| 2 | cldf/pycldf, query 65 | Two touched paths are excluded. Raising the priority of the Markdown command can force a point lookup. |
| 3 | pyexcel/pyexcel, query 37 | One request scores three of four touched paths. Two enter the reported top eight. |

## Run the database demonstration

From the extracted directory, run the following three commands.

```console
python replay.py --case 1 --verify
python replay.py --case 2 --priority 32 --verify
python replay.py --case 3 --verify
```

With the recorded priority, Python reconstructs the query and checks its bytes and response against the original physical R62 transcript. Moving the slider or passing `--priority` changes the tie priority of the indicated path for this read. Every other priority, accepted event, known score and update count stays at its archived value. The setting is a counterfactual input. It does not create an additional observed agent action.

The Python program starts a loopback TCP endpoint and opens `examples.sqlite` read-only. It serializes the competing file IDs, reads each requested posting list from SQLite, intersects it with the anchor's posting list and sends the exact scores in order. With `--verify` it issues a second independent request for the entire width-12 score frontier including all ties, then checks the complete ordered top eight. That comparison request is optional and its work is reported separately. An originally local answer issues zero selective requests. The browser computes the same decisions and encodings from embedded evidence. It reads no database, starts no server and makes no network requests.

## What the counters cover

Wire bytes include the four-byte length prefix, opcode or status and payload in both directions. The displayed full-frontier cost answers the same query on the same prefix; the control has its own cache history in the larger experiment. `full.observed_control` records that control's original action at this position. SQLite payload measures the BLOB bytes actually returned by the source queries. For a point request these are the anchor and requested posting lists. For a full frontier read they are the anchor posting list and incident event bodies. These counts do not measure storage pages read, OS caching, SQL planning or TCP/IP headers. One collection of six projects supplies these illustrations. The per-project experiment is the basis for aggregate cost comparisons.

The package contains the full path-to-ID map, current client information, projected graphs of all eligible events preceding the three queries, and exact reference data for inspecting the ranking offline. These verification fixtures are distributed in addition to the measured client. `verification.json` records the results for each of the 33 priority settings on each fixture. The 1 KiB budget applies to the online serialized cache in the experiment; the HTML, demo database, source prefix, verification fixture and Python objects are outside that measured allocation.

To rebuild from a full checkout, run `python -B experiments/graph_memory_round62/demo/build.py` from the repository root. The extractor reads the separately audited R62 physical frames, replays the client up to each selected query, rebuilds SQLite from chronological path data, checks every point and full-boundary response and packages the six files with fixed ZIP timestamps.
