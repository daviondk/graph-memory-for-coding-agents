# Which sources guarantee the same answer?

This local exhibit lets you protect groups of recorded search results and check whether a file ranking survives every combination of the remaining groups. **Protect** commits a group to every allowed world. **Keep in world** changes only the world displayed on screen. The fixed source is always present.

Run these commands from this directory. Python 3.10+ and its SQLite module serve the exhibit and verify the answers. The browser check additionally uses Playwright for Python with Microsoft Edge installed.

```sh
python -B serve.py --port 8781
```

Open [the exhibit in English](http://127.0.0.1:8781/?lang=en) or [in Russian](http://127.0.0.1:8781/?lang=ru). The language switch preserves the selected window, contract, objective and masks.

## Two examples from SWE-rebench run 4

1. **A leader can change midway.** In window `4-0fe638809695f65ec335-4`, F1 leads both with the fixed source alone and with every group retained. Click **Show counterexample**. Keeping only G1 alongside the fixed source gives F2 and F3 21 score units each and F1 13. F2 wins the tie. Click **Protect minimum** to protect G0 for one additional file mention. Both allowed worlds now keep F1 first. The fixed source costs six mentions. [Counterexample](http://127.0.0.1:8781/?id=4-0fe638809695f65ec335-4&mode=leader&price=mentions&protected=0&retained=2&lang=en) · [English screenshot](leader-en.png)
2. **Same three files, different order.** In window `4-395fb137178f2bed1926-5`, protecting G0 and G1 costs four mentions and guarantees top-three membership in both allowed worlds. Select **Exact top-three order**. With G2 absent, F3 and F2 tie at 273 units and F3 wins on the last-mention key (30 versus 29). Check **Keep in world** for G2. F2 reaches 312 and overtakes F3 in this world. G2 is still optional, so **Show counterexample** restores the failing world. **Protect minimum** adds G2 to the guarantee. The three groups together cost 31 mentions beyond the three fixed mentions. [Order counterexample](http://127.0.0.1:8781/?id=4-395fb137178f2bed1926-5&mode=ordered&price=mentions&protected=3&retained=3&lang=en) · [English screenshot](shortlist-en.png)

Each mention contributes the reciprocal of its original search-result width. The UI shows integer scores at the exact common denominator for each window (42 and 546). The later mention breaks a score tie, with earlier position winning inside the same search result. File aliases F1, F2, … follow full-history rank within the selected window. Expand **How SQLite verifies the guarantee** to see the archive IDs. G0, G1, … are optional groups. E0, E1, … are event positions.

## Query and checks

`GET /api/catalog` lists both window IDs and three contracts. `GET /api/query` accepts `id`, `mode=leader|set|ordered`, `price=groups|mentions`, and integer masks `protected` and `retained`. Bit *i* refers to Gi. Every protected bit must also appear in the retained mask. The response includes both ranked worlds, individual source contributions, the compatible worlds, their violations and the least-cost protection.

[worlds.sql](worlds.sql) ranks every retained subset using grouped sums and last-mention keys. For each protected mask it checks every superset, counts failures and selects a minimum across the masks with zero failures. Ties in protection cost choose the smallest integer mask. **Show counterexample** maximizes the original leader’s rank loss, the number of missing top-three members, or the number of top-three files in the wrong position. Ties choose the smallest retained mask.

```sh
python -B smoke.py --verify
python -B smoke.py --verify --browser
python -B smoke.py --verify --browser --capture .
```

The first command reconstructs all rational votes directly from the archived histories and compares 216 legal HTTP query states across both windows, three contracts and two price objectives. It also checks malformed requests. The second runs the English and Russian interactions in Edge at 1240 × 960 and 390 × 844. The third additionally writes the two English desktop screenshots.

## Русский интерфейс

В [русской версии](http://127.0.0.1:8781/?lang=ru) столбец **Защитить** закрепляет группу во всех допустимых состояниях. Столбец **Оставить** управляет показанным состоянием. В первой сцене нажмите **Открыть контрпример**, затем **Защитить минимум**. Во второй переключите **Состав первых трёх файлов** на **Исходный порядок первой тройки**. Защита состава стоит четыре дополнительных упоминания, а защита порядка — 31.

The underlying experiments document the [leader guarantee](../protect/PROTOCOL_RU.md), the [top-three contracts](../protect/shortlist/PROTOCOL_RU.md) and [native SQLite withdrawal queries](../sql/REPORT_RU.md). The [earlier R80 exhibit](../../graph_memory_round80/exhibit/README.md) asks which sources to withdraw so a rival passes the original leader.
