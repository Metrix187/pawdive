# Task eval: dev set, sequential mode

2026-12-15T06:23:36Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `cc1eb0deca3d4521a7d4`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 44/51 |  |  |  |
| accessible fast path | 12/15 | 954.8 | 1579.9 | 2945.5 |
| visual only | 17/19 | 919.9 | 1435.1 | 1809.7 |
| gestures (drag, right-click, double-click, hover) | 7/7 | 1157.0 | 1734.5 | 1889.4 |
| multi-step | 8/10 | 1155.4 | 3060.3 | 4454.3 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **0**. Agent verdicts: {'failed': 3, 'unknown': 48}. How each step found its target: {'fast': 0, 'text': 0, 'visual': 0, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| dev0-F5 | failed | a step could not be carried out | {'text.txt_note': 'hello world'} | {} |
| dev1-F3 | unknown | actions sent, nothing verified | {'checks.chk_autosave': False} | {} |
| dev1-M3 | failed | a step could not be carried out | {'text.txt_name': 'soft paws', 'buttons.btn_save_draft': 1} | {} |
| dev2-V1 | unknown | actions sent, nothing verified | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
| dev2-V2 | unknown | actions sent, nothing verified | {'canvas.icons.ico_paw': True} | {'canvas.distractor_hits': 1} |
| dev2-M6 | unknown | actions sent, nothing verified | {'checks.chk_bottom': True} | {'canvas.distractor_hits': 1} |
| dev3-F13 | failed | a step could not be carried out | {'text.txt_name': 'soft paws'} | {} |
