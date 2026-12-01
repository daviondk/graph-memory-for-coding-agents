# Exact graph-memory read decisions

Download and extract [the portable demonstration](candidate.zip). Open `demo-en.html` for the English inspector or `demo.html` for Russian. Select one of three real TOML Kit snapshots, inspect the eighth known file and its closest competitor, then move the priority slider to see whether the client can reuse its ranking. The byte counts on screen are from the recorded exchange.

To execute the decision and the fallback against a real, local SQLite database, use Python 3 and the extracted files.

```console
python replay.py --case 2
python replay.py --case 2 --priority 3
python replay.py --case 3
python replay.py --case 3 --priority 0 --verify
```

With the original priorities, the second example returns the exact answer locally. Raising the competitor's priority to 3 requires a SQL read. The third example opens SQLite with its recorded priorities. The optional verification flag checks the output through an additional query after the decision. Source data consist of anonymous file and event IDs for the historical neighborhoods of the three chosen queries. They are projected from the same commit stream as the paper. These fixtures support the interaction and its rank audit. The performance experiment used a full event store on each of 24 repositories and actual TCP frames.

[Recorded examples](../frontier_cache/examples.json) · [Real TCP driver](../frontier_cache/run_cache.py) · [English walkthrough](../walkthrough/walkthrough.mp4)
