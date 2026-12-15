# Model bake-off

Generated 2026-12-15T05:19:12Z on NVIDIA GeForce RTX 4060 Laptop GPU (driver 621.14), llama.cpp server, commit `ed709c2b84` + uncommitted changes. Evidence class: **hardware-measured**.

Dataset: 200 labelled targets on 12 real screen captures of the fixture's **dev** variants (dev0, dev1, dev2, dev3; effective scale 100%, 125%, 150%). The held-out variants are not in here. A hit means the predicted point lands inside the target's ground-truth box.

Target mix: button 16, checkbox 12, chip 12, dialog 8, icon 40, menu 20, menuitem 8, radio 24, similar 24, swatch 24, textfield 8, toggle 4.

| model | hit rate | parse valid | first token p50 ms | total p50 ms | total p95 ms | out tokens p50 | load ms | GPU peak total MiB | GPU delta MiB | files MiB |
|---|---|---|---|---|---|---|---|---|---|---|
| qwen3vl-2b-q4 | 196/200 (98.0%) | 100.0% | 601.8 | 830.0 | 1052.9 | 35 | 2520 | 4790 | 2719 | 1837 |
| qwen3vl-2b-q4-lean | 196/200 (98.0%) | 100.0% | 574.1 | 802.7 | 1043.9 | 35 | 2082 | 4419 | 2359 | 1480 |
| qwen3vl-2b-q8 | 198/200 (99.0%) | 100.0% | 581.5 | 910.6 | 1270.8 | 35 | 2967 | 5485 | 3424 | 2530 |
| gui-owl-1.5-2b-q4 | 194/200 (97.0%) | 100.0% | 704.1 | 936.0 | 1052.0 | 35 | 2458 | 4797 | 2741 | 1837 |
| gui-owl-1.5-2b-q8 | 196/200 (98.0%) | 100.0% | 579.9 | 905.7 | 1260.6 | 35 | 2970 | 5476 | 3430 | 2530 |
| mai-ui-2b-q4 | 200/200 (100.0%) | 100.0% | 697.8 | 1029.6 | 1164.2 | 49 | 2272 | 4786 | 2740 | 1837 |
| mai-ui-2b-q8 | 199/200 (99.5%) | 100.0% | 681.5 | 1147.7 | 1409.4 | 50 | 2929 | 5473 | 3427 | 2530 |

Latency is for a screenshot the server has *not* just seen (items are interleaved across captures). Asking again about an unchanged screen reuses llama.cpp's prompt cache and is much faster:

| model | warm-up totals ms | same-screen repeat totals ms |
|---|---|---|
| qwen3vl-2b-q4 | [955.1, 261.0] | [261.9, 278.4, 265.5, 268.1, 279.5] |
| qwen3vl-2b-q4-lean | [971.1, 280.1] | [248.9, 263.5, 250.3, 266.8, 262.7] |
| qwen3vl-2b-q8 | [1069.7, 357.6] | [355.8, 379.4, 371.0, 389.7, 389.7] |
| gui-owl-1.5-2b-q4 | [959.8, 260.8] | [251.1, 280.2, 258.4, 267.6, 276.0] |
| gui-owl-1.5-2b-q8 | [1087.7, 402.6] | [359.5, 387.0, 356.5, 365.2, 375.8] |
| mai-ui-2b-q4 | [1010.9, 317.2] | [395.6, 863.7, 908.1, 841.7, 819.4] |
| mai-ui-2b-q8 | [1235.3, 521.4] | [502.0, 992.8, 982.2, 1019.4, 993.7] |

## Hit rate by target type

| model | button | checkbox | chip | dialog | icon | menu | menuitem | radio | similar | swatch | textfield | toggle |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| qwen3vl-2b-q4 | 100% | 92% | 100% | 100% | 92% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| qwen3vl-2b-q4-lean | 100% | 92% | 100% | 100% | 92% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| qwen3vl-2b-q8 | 100% | 100% | 100% | 100% | 95% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| gui-owl-1.5-2b-q4 | 100% | 83% | 100% | 100% | 92% | 100% | 100% | 100% | 96% | 100% | 100% | 100% |
| gui-owl-1.5-2b-q8 | 100% | 92% | 100% | 100% | 92% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| mai-ui-2b-q4 | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |
| mai-ui-2b-q8 | 100% | 100% | 100% | 100% | 98% | 100% | 100% | 100% | 100% | 100% | 100% | 100% |

## Hit rate by variant

| model | dev0 | dev1 | dev2 | dev3 |
|---|---|---|---|---|
| qwen3vl-2b-q4 | 98% | 100% | 94% | 100% |
| qwen3vl-2b-q4-lean | 98% | 100% | 94% | 100% |
| qwen3vl-2b-q8 | 100% | 100% | 96% | 100% |
| gui-owl-1.5-2b-q4 | 98% | 98% | 92% | 100% |
| gui-owl-1.5-2b-q8 | 98% | 100% | 94% | 100% |
| mai-ui-2b-q4 | 100% | 100% | 100% | 100% |
| mai-ui-2b-q8 | 100% | 100% | 98% | 100% |

## Selection

Rule (fixed before scoring): highest dev hit rate; within the tie band, p50 total latency within 5% of the fastest counts as equally fast; among those lower peak vram, then more hits, then lower latency. Floors: parse validity >= 95%, peak total GPU memory <= 7168 MiB, tie band 2%.

Eligible: qwen3vl-2b-q4, qwen3vl-2b-q4-lean, qwen3vl-2b-q8, gui-owl-1.5-2b-q4, gui-owl-1.5-2b-q8, mai-ui-2b-q4, mai-ui-2b-q8. Within the tie band of the best hit rate: qwen3vl-2b-q4-lean, qwen3vl-2b-q4, gui-owl-1.5-2b-q8, qwen3vl-2b-q8, mai-ui-2b-q4, mai-ui-2b-q8. **Selected: qwen3vl-2b-q4-lean**.

GPU peak total includes the desktop compositor and whatever else was on the GPU (baseline is in summary.json). Raw per-item rows, including each model's reply text, are in `raw_<model>.jsonl` next to this file.
