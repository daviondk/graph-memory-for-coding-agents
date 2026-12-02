# Ordered provenance for agent memory

Unzip the archive into a folder, open a terminal there and run:

```sh
python review.py
```

Open the loopback address printed in the terminal. Both exhibits use SQLite in memory. All runtime code, interface assets and two anonymous trace fixtures are included. A standard Python 3.10+ installation with SQLite is sufficient. No package installation, network service, model, research checkout or account is required. `python review.py --open` also opens the landing page in your browser. Ctrl+C stops the local services.

**Can this query skip SQLite?** Select **Local miss** on the archived Cursor source. Ordinary XOR issues a SELECT, while Fixed 5 and Adaptive eliminate every possible slot and return locally. Choose **Tag false positive** to inspect the exact lookup after a high input bit changes. **Exact hit** reconstructs the complete source. Switching to the constructed source changes Adaptive’s tag depth from eight bits to five.

**Which earlier searches found this file?** Choose the old-only opening and switch from the latest search to whole history. Source S0 reappears. The multiple-source opening returns two ordered 11-file lists. Inspect each method’s returned bytes and row keys; the modeled framing is reported separately. These small fixtures illustrate actual archived reads. The original agents did not call this hypothetical provenance interface.

For an automated check, run `python review.py --check`. It validates the SHA-256 manifest, starts both production servers in isolated Python processes, verifies their local assets and evaluates real SQLite query cases, then stops the servers. The extractable manifest `INCLUDE.json` lists the size and SHA-256 of every other file in the bundle. The ZIP comment records the manifest’s own digest.

The optional [24-second walkthrough](https://github.com/daviondk/graph-memory-for-coding-agents/blob/faa5c95d26d67c23ab8680f3f156200e0f9c7e3e/experiments/graph_memory_round84/video/walkthrough.mp4) is hosted separately. The two exhibits run offline.

