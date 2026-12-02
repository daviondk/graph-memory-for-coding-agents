# The cost of a rank change

Open [index.html](index.html) locally in a browser. The single HTML file includes the program and ten anonymized historical search results from the largest observed occurrence saving. It works offline. Per-case file aliases preserve the original order of each search and recurring file identity. The interface contains no task text, source code, file paths or original file identifiers.

Select **Fewest groups** and **Fewest file mentions**, then set a price per group and a price per file mention. Both objectives move F09 from position 15 to position 2. Four groups contain 59 mentions. Five jointly selected groups contain 42. The sets overlap on G6 and G7. Open any group to see the file aliases and individual searches that contribute its cost. Seven optional groups have 128 possible subsets, of which eight put F09 second.

The two undominated options trade one extra group for 17 fewer occurrences. With group price *g* and mention price *m*, the five-group option wins exactly when *g < 17m*. Equal costs choose the four-group option. An occurrence represents one listed file in one search. The prices are adjustable proxies for the effort of reviewing evidence. The browser recomputes all rankings using integer scores, with chronological and within-result position tie-breaking.

## Reproduce

From this directory, the standard-library Python check reconstructs the projected example, independently ranks every mask using rational arithmetic and verifies the recorded objectives. The optional browser check exercises both presets, both sliders, the expanding evidence table, the 150 price pairs and narrow-screen layout in Playwright. It can use the installed Edge/Chrome binary on Windows or Playwright Chromium elsewhere.

```powershell
python -B build.py --verify
python -B check.py --verify
python -B check.py --browser --verify
```

[Source case](../examples.json) · [Verification record](verification.json) · [Experiment and selection rule](../REPORT_RU.md)
