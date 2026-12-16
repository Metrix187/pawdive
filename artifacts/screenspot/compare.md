# ScreenSpot-v2, hardware-measured, one run each

Dataset `OS-Copilot/ScreenSpot-v2` at `5efbb1f1`. Rules: DECISIONS.md D43. PawDive source `d420f51d8ac5d712bf5e`, Dexter-1 run at source `d420f51d8ac5d712bf5e`.

| slice | PawDive (reader + model + second look + adjective check) | PawDive's model alone, one look | Dexter-1 0.8B |
|---|---|---|---|
| desktop + web (headline) | 682/771 (88.5%) | 682/771 (88.5%) | 520/771 (67.4%) |
| desktop | 307/334 (91.9%) | 305/334 (91.3%) | 205/334 (61.4%) |
| desktop, text | 182/194 (93.8%) | 186/194 (95.9%) | 136/194 (70.1%) |
| desktop, icon | 125/140 (89.3%) | 119/140 (85.0%) | 69/140 (49.3%) |
| web | 375/437 (85.8%) | 377/437 (86.3%) | 315/437 (72.1%) |
| web, text | 217/234 (92.7%) | 220/234 (94.0%) | 194/234 (82.9%) |
| web, icon | 158/203 (77.8%) | 157/203 (77.3%) | 121/203 (59.6%) |
| mobile | 421/501 (84.0%) | 462/501 (92.2%) | 153/501 (30.5%) |
| mobile, text | 262/290 (90.3%) | 285/290 (98.3%) | 111/290 (38.3%) |
| mobile, icon | 159/211 (75.4%) | 177/211 (83.9%) | 42/211 (19.9%) |
| everything | 1103/1272 (86.7%) | 1144/1272 (89.9%) | 673/1272 (52.9%) |

PawDive time per item p50 3159.3 ms, Dexter-1 1396.4 ms (to the end of its click).
PawDive found 88 items by reading the screen (82 of them right) and the rest with the model.
Dexter-1 pressed something on 1186 of 1272 items; endings: {'error': 18, 'released': 1187, 'timed out': 67}.

## Only the items where Dexter-1 was shown the whole picture

Worked out after the scores were in (see the results note under D43), so treat it as a footnote. Same answers as above, nothing was re-run.

| slice | items it saw whole | PawDive | PawDive's model alone | Dexter-1 0.8B | views its server refused | targets outside its view |
|---|---|---|---|---|---|---|
| desktop | 223 of 334 | 209/223 (93.7%) | 206/223 (92.4%) | 150/223 (67.3%) | 18 | 15 |
| web | 437 of 437 | 375/437 (85.8%) | 377/437 (86.3%) | 315/437 (72.1%) | 0 | 0 |
| mobile | 77 of 501 | 64/77 (83.1%) | 67/77 (87.0%) | 44/77 (57.1%) | 0 | 290 |
| everything | 737 of 1272 | 648/737 (87.9%) | 650/737 (88.2%) | 509/737 (69.1%) | 18 | 305 |
