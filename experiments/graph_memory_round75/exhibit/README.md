# Replay a change in rank

Run `python -B serve.py` from this directory, then open [the F8 case](http://127.0.0.1:8775/case?mask=7). Python's standard library rebuilds a temporary SQLite database from the archived sessions. The service binds to loopback. `--db PATH` reuses an existing R73 database and `--port N` changes the listener.

Uncheck **Keep E1**. F3 takes the lead and E2 becomes relevant. Uncheck **Keep E2**. F8 reaches second place while its own score stays at 1/5. Each URL preserves the current sources. The linked SQLite response exposes the ranking used on screen. **All sessions** opens the full archive. [Observed source groups and ranks](../prior/example.json) · [Results and shortest-path proof](../prior/REPORT_RU.md)

Run `python -B verify.py --verify` with Python Playwright and Microsoft Edge to replay the interaction on desktop and phone layouts. The check uses a disposable loopback server and compares the displayed ranks with SQLite for each reachable state. [Browser verification](verification.json) · [Intermediate state](guided-scene.png)

## Guidance for any archive window

`GET /api/guidance?sid=3&stop=3&mode=independent&file=8&mask=7&k=2` accepts a numeric SQLite session ID, the final search event in the window, grouping mode (`independent` or `grouped` where available), the raw file ID, a legal retained-source mask, and a positive exact rank. The raw ID can exceed the range of exact JavaScript integers. Pass it as a decimal string. The response includes the current rank and exact score, the SQLite ranking, and each eligible group's mask, archive event numbers and file IDs touched. To withdraw a listed group, clear its bits from the current mask. Bit zero denotes the earliest event in this window. Pinned sources must remain present, and optional groups move as units.

* **Independent searches.** The full mask 7 gives F8 rank 8 and returns only E1 (mask 1). With mask 6 the file ranks 6 and the only listed group is E2 (mask 2). Mask 4 reaches rank 2. [Start with all searches](http://127.0.0.1:8775/api/guidance?sid=3&stop=3&mode=independent&file=8&mask=7&k=2)
* **Grouped searches.** At the full mask 15, raw file `4339409859939438` (F4) ranks 4. Group E1+E2 (mask 3) and E3 (mask 4) both touch leaders. Withdrawing E3 reaches rank 2 at mask 11. Withdrawing E1+E2 makes F4 absent at mask 12. [Inspect the grouped window](http://127.0.0.1:8775/api/guidance?sid=107&stop=4&mode=grouped&file=4339409859939438&mask=15&k=2)

**What the set means.** For a file below the requested rank, every successful sequence of further withdrawals must touch at least one current top-`k` file. For a file above it, a successful sequence must touch the file itself. Withdrawing sources can only lower a file's score and can only weaken its tie-break position. The returned groups cover all eligible ways to make the necessary change. Because withdrawals commute, a successful sequence can be reordered to start with a listed group. An individual suggestion may leave the file below rank `k`, remove it entirely, or belong to a state with no successful continuation. `attained` means the file already has rank `k`. `unreachable` covers an absent file, too few remaining files, or a required change with no removable support.

Run `python -B check_guidance.py --verify` for the HTTP and descendant-state checks. The archived video verifier also compares four live captioned frames with the original frame hashes. [Guidance verification](guidance-verification.json) · [Captioned walkthrough](video/README.md)
