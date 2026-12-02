# Can a file rank second?

This offline demo queries the observed file-search history of a coding agent. A visitor chooses a file and asks whether some permitted withdrawal of earlier sources can put it **exactly second**. The server returns a concrete set of retained sources when such a set exists. Visitors can replay it or construct another admissible set and inspect every resulting rank.

## Start the demo

From this directory in the full research checkout, run the following command and open the loopback address that it prints. The server uses Python 3.10+ and its standard SQLite library. The checkout supplies the frozen inputs and the implementation in the neighboring rounds.

```powershell
python -B app.py serve --port 8765
```

By default the server builds its archive once in a temporary directory, opens a read-only connection for each request and cleans up on normal shutdown. To keep an archive across restarts, choose an unused filename.

```powershell
python -B app.py build memory.sqlite
python -B app.py serve --db memory.sqlite
python -B app.py query --db memory.sqlite --sid 107 --stop 4 --mode grouped --file 4339409859939438 --mask 11
```

## Try a source withdrawal

1. Select **A grouped withdrawal**. In run 3, session `0c0c9303ff9033d80f4b`, F4 initially ranks fourth. The latest source E4 is pinned. E1 and E2 belong to the same optional group.
2. Select **Replay witness**. Mask 11 retains E1, E2 and E4, withdrawing E3. F4 now ranks second. F4 and the leader F5 both score 13/36. Their latest retained mention is in E2, which lists F5 before F4. The table shows both scores, and the evidence panel lists F4's source positions.
3. Toggle an optional group or restore all sources. Each change issues a fresh query. Select **An independent withdrawal** for a separate session where withdrawing just E2 moves F1 from third to second.
4. Choose any listed session, window, available mode and file. F-numbers are display aliases assigned in first-observed order within the session. The underlying numeric address is the frozen archive's anonymized file ID. Original source paths are unavailable here. A file can be present in the full window yet unable to reach second place. A file that has no source in that window has no rank under any mask.

![Grouped witness replay, with F4 in second place](service-desktop.png)

## What the database computes

The archive stores each observation once, together with the ordered file mentions, the retained windows and the available withdrawal groups. A secondary index on session, file, observation and position serves the selected file's provenance. There are 308 sessions, 1,373 windows, 5,958 file mentions and 2,259 window–policy combinations across runs 2, 3 and 4. Every window supports independent withdrawal of optional observations. Runs 3 and 4 also support withdrawal by recorded group. The latest block remains pinned in both modes.

For each retained observation with original width `w`, each listed file receives `1/w`. SQLite sums exact integer-scaled weights, then uses the latest retained supporting event and its within-event order to break ties. The page renders the reduced fractions. The [exact decision operator](../position/reach.py) searches the admissible masks for the named file. SQLite separately recomputes the returned mask's complete ranking before displaying it. The database contains no stored witness answers. These results concern ranks in the observed memory window. They do not measure subsequent task completion.

The HTTP endpoints are `/api/catalog`, `/api/window?sid=107&stop=4&mode=grouped` and `/api/query?sid=107&stop=4&mode=grouped&file=4339409859939438&mask=11`. Omitting the mask retains all sources. Substituting mask 9 splits the E1/E2 group and returns HTTP 400. A valid query without a witness returns HTTP 200 and a null witness.

## Verification

```powershell
python -B verify.py --verify
```

Verification needs Playwright and a local supported browser. The independent rational-arithmetic oracle exhausts all masks on five fixed windows/policies from the three runs. It checks the complete SQL order for 24 masks and 93 target queries over HTTP, including 14 positive witnesses and 79 unattainable targets. Five additional queries cover unknown files. The archive reconstruction check compares every one of the 2,259 window–policy combinations against the frozen source. Browser checks cover grouped and independent withdrawal, manual toggles, an unattainable known file and an absent file on the desktop, plus a narrow-screen layout. Add `--render` to update the screenshot. The [verification receipt](verification.json) records the HTTP statuses, browser checks, archive size and implementation digests.
