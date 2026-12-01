# Selective reads in a co-change graph

[Play the 74-second English walkthrough](walkthrough.mp4) · [English captions](captions.srt) · [Open the offline demonstration](../demo/index.html) · [Download the SQLite companion](../demo/candidate.zip)

The walkthrough follows two real snapshots. For the Markdown parser, the selective read returns one score and transfers 14 bytes. The recorded complete refill transfers 34 bytes and produces the same eight ranked files. In the CLDF library the recorded answer requires zero bytes. Changing the priority of a Markdown command from zero to two makes it a possible competitor. SQLite returns its exact score of two, below the cutoff of four. The eight paths remain in the same order. The slider changes a single input on a fixed historical state. [Recorded cases](../demo/cases.json) · [Evaluation protocol](../point_refill/PROTOCOL.md)

| Start | Scene |
|---|---|
| 0:00 | Reading a co-change graph |
| 0:12 | One score settles the tie |
| 0:24 | Point lookup and complete refill |
| 0:38 | A recorded local answer |
| 0:50 | Change a tie priority |
| 1:02 | Inspect the exchange |

The recorder opens the offline page in Microsoft Edge, captures the actual menu and keyboard operations, and adds a pointer, captions and English narration. Capture assertions compare the displayed ordered IDs, scores, bytes and database work with queries to the packaged read-only SQLite database over loopback TCP. The browser itself replays embedded data. Verification repeats the interactions, synthesizes the same voice, decodes the complete MP4, and compares each decoded scene with a new capture and its audio with the generated narration. [Recorder](record_demo.py) · [Narration](scenes.json) · [Verification](verification.json)

The file contains 1,855 H.264 frames at 25 fps, 1280 × 816 pixels, and mono AAC narration. Duration is 74.20 seconds and size is 2,006,716 bytes. SHA-256 is `b1e2c6cad5be17f83a47875b5cb39c8e5982dbbac288e78c671637823d1c375d`.

From a checkout with Windows, Microsoft Edge, the Microsoft Zira Desktop voice, Playwright, NumPy, Pillow and FFmpeg on the command path, run `python -B experiments/graph_memory_round62/walkthrough/record_demo.py --verify`. Omitting `--verify` records the video and captions again.
