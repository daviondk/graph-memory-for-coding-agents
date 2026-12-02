# Explain the second rank

Start the local demo from this directory in the full research checkout. The default opens a temporary SQLite archive in the project on D: and removes it on normal shutdown. The server listens only on loopback. Python and its standard SQLite library run the demo.

```powershell
python -B explain_app.py --port 8766
```

Open [the explanation view](http://127.0.0.1:8766/explain) or [the grouped example](http://127.0.0.1:8766/explain?case=grouped). The link in the page header opens the [underlying SQLite archive explorer](http://127.0.0.1:8766/). Use `--db PATH` to reuse an existing archive built by the original service. Each displayed state has a local URL that can be copied and revisited.

## A one-change witness and four locks

The first example contains 16 independently recorded searches with E16 required. With all other events active, F40 is third. The file ranks second in 7,104 of the 32,768 allowed group assignments.

- Select **Replay nearest witness**. Withdrawing E11 alone moves F40 to second. The first valid witness returned by the reference solver differs in ten groups.
- Select **Restore all groups**. Holding E4, E5, E10 and E11 ON prevents F40 from reaching second place for any assignment of the other groups. Four is the smallest number of locks; the greedy method uses fourteen.
- Toggle one of the retained searches or change the file. The view recomputes distance, affected groups, blocking locks and the exact SQLite score at the selected state.

![Changing one of the recorded searches](explain-desktop.png)

## A lock that retains an OFF value

Select **Grouped withdrawals** and leave F4 selected. E1 and E2 share one switch. E4 is always active. Withdraw E3 and F4 ranks second. Turn E1 + E2 OFF as well. F4 is now absent, and keeping this group OFF prevents every witness. Switching that group back ON restores second place. The URL can also [open this state directly](http://127.0.0.1:8766/explain?case=grouped&file=4339409859939438&world=0). [Mobile screenshot](explain-mobile.png)

A lock is a sufficient condition for impossibility relative to the current assignment. It records both the group identity and its current ON/OFF value. With no witnesses, zero locks suffice. At a witness, fixing any subset to its present values leaves that witness feasible.

## Implementation and verification

The HTTP handler obtains the real source window, group masks, file aliases and actual current score from SQLite. It builds and caches one exact bitmap per example using the same round's materialization code. The certificate operator reads the current assignment and that bitmap. The first-witness comparator uses the existing decision operator. Cases are selected examples from the earlier audit. The interface does not use a model or access external servers. [HTTP implementation](explain_app.py) · [SQLite service](../service/database.py) · [Bit-sliced materialization](../bitmap/operators.py) · [Certificate algorithm](certificates.py)

```powershell
python -B check_interface.py --verify
```

The check uses Playwright and Edge/Chromium, starts a temporary loopback server and compares the explanations with an independent ordering of each of the 32,772 legal assignments across both examples. It tests the nearest and arbitrary witnesses, exact and greedy lock costs, grouped OFF locks, the absence and already-second states, shared-state URLs, invalid parameters, network isolation and desktop/mobile navigation into the original explorer. Screenshots are regenerated only with `--render`. [Verification receipt](interface-verification.json) · [Test program](check_interface.py)
