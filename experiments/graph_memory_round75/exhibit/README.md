# Replay a change in rank

Run `python -B serve.py` from this directory, then open [the F8 case](http://127.0.0.1:8775/case?mask=7). Python's standard library rebuilds a temporary SQLite database from the archived sessions. The service binds to loopback. `--db PATH` reuses an existing R73 database and `--port N` changes the listener.

Uncheck **Keep E1**. F3 takes the lead and E2 becomes relevant. Uncheck **Keep E2**. F8 reaches second place while its own score stays at 1/5. Each URL preserves the current sources. The linked SQLite response exposes the ranking used on screen. **All sessions** opens the full archive. [Observed source groups and ranks](../prior/example.json) · [Results and shortest-path proof](../prior/REPORT_RU.md)

Run `python -B verify.py --verify` with Python Playwright and Microsoft Edge to replay the interaction on desktop and phone layouts. The check uses a disposable loopback server and compares the displayed ranks with SQLite for each reachable state. [Browser verification](verification.json) · [Intermediate state](guided-scene.png)
