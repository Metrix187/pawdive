# Model bake-off

Generated 2026-12-14T23:17:59Z on NVIDIA GeForce RTX 4060 Laptop GPU (driver 621.14), llama.cpp server, commit `54d2f2b4e2` + uncommitted changes. Evidence class: **hardware-measured**.

Dataset: 200 labelled targets on 12 real screen captures of the fixture's **dev** variants (dev0, dev1, dev2, dev3; effective scale 100%, 125%, 150%). The held-out variants are not in here. A hit means the predicted point lands inside the target's ground-truth box.

Target mix: button 16, checkbox 12, chip 12, dialog 8, icon 40, menu 20, menuitem 8, radio 24, similar 24, swatch 24, textfield 8, toggle 4.

| model | hit rate | parse valid | first token p50 ms | total p50 ms | total p95 ms | out tokens p50 | load ms | GPU peak total MiB | GPU delta MiB | files MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| qwen3vl-2b-q4 | 196/200 (98.0%) | 100.0% | 542.9 | 773.0 | 843.9 | 35 | 2763 | 4949 | 2918 | 1837 |
| qwen3vl-2b-q8 | 198/200 (99.0%) | 100.0% | 537.8 | 867.6 | 926.3 | 35 | 2918 | 5645 | 3625 | 2530 |
| gui-owl-1.5-2b-q4 | 194/200 (97.0%) | 100.0% | 544.0 | 774.2 | 932.8 | 35 | 2840 | 4953 | 2930 | 1837 |
| gui-owl-1.5-2b-q8 | 197/200 (98.5%) | 100.0% | 539.0 | 868.5 | 932.5 | 35 | 3090 | 5642 | 3620 | 2530 |
| mai-ui-2b-q4 | 200/200 (100.0%) | 100.0% | 551.6 | 887.4 | 1087.9 | 50 | 2789 | 4968 | 2950 | 1837 |
| mai-ui-2b-q8 | 199/200 (99.5%) | 100.0% | 539.7 | 1012.3 | 1220.2 | 50 | 3070 | 5643 | 3628 | 2530 |

Latency is for a screenshot the server has *not* just seen (items are interleaved across captures). Asking again about an unchanged screen reuses llama.cpp's prompt cache and is much faster:

| model | warm-up totals ms | same-screen repeat totals ms |
|---|---|---|
| qwen3vl-2b-q4 | [1026.2, 277.2] | [263.5, 284.0, 276.6, 281.6, 280.1] |
| qwen3vl-2b-q8 | [1114.4, 389.4] | [381.9, 387.7, 366.2, 387.3, 393.1] |
| gui-owl-1.5-2b-q4 | [1026.2, 285.6] | [271.9, 296.8, 285.9, 285.0, 288.6] |
| gui-owl-1.5-2b-q8 | [1076.9, 390.5] | [360.8, 392.0, 365.9, 375.8, 385.1] |
| mai-ui-2b-q4 | [1050.5, 334.7] | [419.9, 846.0, 929.7, 889.4, 846.8] |
| mai-ui-2b-q8 | [1242.6, 539.7] | [517.3, 1010.2, 1004.8, 1068.9, 1041.1] |

## Hit rate by target type

| model | button | checkbox | chip | dialog | icon | menu | menuitem | radio | similar | swatch | textfield | toggle |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| qwen3vl-2b-q4 | 100% | 92% | 100% | 100% | 92% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| qwen3vl-2b-q8 | 100% | 100% | 100% | 100% | 95% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| gui-owl-1.5-2b-q4 | 100% | 75% | 100% | 100% | 92% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| gui-owl-1.5-2b-q8 | 100% | 100% | 100% | 100% | 92% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| mai-ui-2b-q4 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| mai-ui-2b-q8 | 100% | 100% | 100% | 100% | 98% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |

## Hit rate by variant

| model | dev0 | dev1 | dev2 | dev3 |
|---|---|---|---|---|
| qwen3vl-2b-q4 | 98% | 100% | 94% | 100% |
| qwen3vl-2b-q8 | 100% | 100% | 96% | 100% |
| gui-owl-1.5-2b-q4 | 96% | 100% | 92% | 100% |
| gui-owl-1.5-2b-q8 | 100% | 100% | 94% | 100% |
| mai-ui-2b-q4 | 100% | 100% | 100% | 100% |
| mai-ui-2b-q8 | 100% | 100% | 98% | 100% |

## Selection

Rule (fixed before scoring): highest dev hit rate; within the tie band prefer lower p50 total latency, then lower peak vram. Floors: parse validity >= 95%, peak total GPU memory <= 7168 MiB, tie band 2%.

Eligible: qwen3vl-2b-q4, qwen3vl-2b-q8, gui-owl-1.5-2b-q4, gui-owl-1.5-2b-q8, mai-ui-2b-q4, mai-ui-2b-q8. Within the tie band of the best hit rate: qwen3vl-2b-q4, qwen3vl-2b-q8, gui-owl-1.5-2b-q8, mai-ui-2b-q4, mai-ui-2b-q8. **Selected: qwen3vl-2b-q4**.

Selection history: the summary first said **qwen3vl-2b-q8** (tie band: qwen3vl-2b-q8, gui-owl-1.5-2b-q8, mai-ui-2b-q4, mai-ui-2b-q8), replaced 2026-12-14T23:18:52Z without re-measuring anything. Why is in DECISIONS.md (D21).

GPU peak total includes the desktop compositor and whatever else was on the GPU (baseline is in summary.json). Raw per-item rows, including each model's reply text, are in `raw_<model>.jsonl` next to this file.
