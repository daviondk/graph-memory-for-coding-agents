# Grouped evidence replay in 42 seconds

[Play the four-scene walkthrough](walkthrough.mp4) · [English subtitles](captions.srt) · [Open the recorded application](../demo/grouped-replay.html)

The video follows two recorded coding-agent search histories. Each scene shows a real control action in the frozen offline browser application. F4 gains a top-three guarantee when E95 and E98 must stay together. For F2 in a different history the same constraint removes its only route into the top three. The ranks describe counterfactual search evidence; the recorded agent did not execute the hypothetical withdrawals. [Experiment and exact bounds](../groups/REPORT_RU.md) · [Browser verification for the full interactive demo](../demo/README.md)

| Start | Action and result |
|---|---|
| 0:00 | In the first history choose the best grouped replay. The compulsory E104 alone puts F4 first. |
| 0:10.64 | Replay the independent worst case. E98 and E104 remain, E95 is absent, and F4 ranks eighth. |
| 0:21.00 | Replay the grouped worst case. With E95 and E98 moving together, F4 ranks second. |
| 0:31.60 | In the second history compare best replays. With E70 pinned, F2 moves from third to fourth when E60 and E65 must move together. |

The file contains 41.92 seconds of H.264 video at 1280 × 816 and 25 fps, with English AAC narration and burned-in captions. The underlying application received only a local file request. Each scene was checked against its selected case, pins, active events, policy, rank and attainable range. The entire MP4 was decoded. Each steady frame was compared with a fresh browser capture and each decoded audio segment with its independently regenerated speech. The four reference-frame mean absolute errors were below 1.42 on the 0–255 scale, and all waveform correlations exceeded 0.9998. The temporary source screenshots and WAV files are discarded. [Verification receipt](verification.json) · [Script and scene text](scenes.json)

Reproduce from this directory on Windows with Python, Playwright, Chrome, ffmpeg and Microsoft Zira Desktop. Run `python -B record_demo.py` to rebuild or `python -B record_demo.py --verify` to check the published movie and subtitle file. The recorder reuses the [R68 encoding and verification pipeline](../../graph_memory_round68/walkthrough/record_demo.py). The 879,291-byte MP4 has SHA-256 `2f2bda441a048b3fe15e15fbdcc43369a5245a6f5d388cd1ccc85c75c89ae5f3`.
