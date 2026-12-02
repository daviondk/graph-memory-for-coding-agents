# Live archive-explorer walkthrough

[Play the 30-second MP4](archive-explorer.mp4) · [Run the same explorer offline](../exhibit/archive-explorer.zip) · [Demo paper](../paper/paper.pdf)

The video was recorded from one browser page connected to the R86 SQLite server. Controls are changed on the running page and the viewport scrolls to the corresponding rows. The English captions report live values for the same file open. The video is silent.

| Time | Recorded interaction |
|---|---|
| 0–5 s | Open the explorer with the 99-session, 1,121-open panel. |
| 5–10 s | Switch the dictionary query at session 01, step 23 to unfiltered SQL. The open of F15 transfers 258 bytes. |
| 10–15 s | Push the source predicate into SQL. Only S0 is requested and the exchange falls to 131 bytes. |
| 15–20 s | Switch to receiver-side coding on the same open. The reply falls from 111 to 96 bytes. |
| 20–25 s | Compare the strong DEFLATE/relative-row menu. It also reaches 96 reply bytes. |
| 25–30 s | Switch to the eviction example at step 34 in session 06. The hybrid needs zero archive calls, the dictionary needs one and exchanges 52 bytes. |

H.264 / YUV 4:2:0, 1,180 × 876, 240 frames at 8 fps, 2,278,467 bytes. SHA-256 `114336c8be7e026b1b18549beccf06407139dc6be2d67e0507750fc8b21149ac`. From this directory use `python -B walkthrough.py --verify` to recreate the six live states, verify their receipts, decode the complete MP4 and compare sampled video pixels and captions. Add `--preview <path.png>` for a contact sheet. Use `--record` to capture a replacement using Edge, Playwright, Pillow, NumPy, FFmpeg and ffprobe.
