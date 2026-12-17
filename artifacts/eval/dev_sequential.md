# Task eval: dev set, sequential mode

2026-12-17T01:52:07Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `a187e9d416a30c8cda33`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 52/62 |  |  |  |
| accessible fast path | 12/15 | 913.5 | 1584.8 | 2944.8 |
| visual only | 20/24 | 1156.1 | 1661.3 | 1797.8 |
| gestures (drag, right-click, double-click, hover) | 12/12 | 1098.4 | 1799.5 | 2225.2 |
| multi-step | 8/11 | 928.7 | 2885.7 | 4351.0 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **0**. Agent verdicts: {'failed': 3, 'unknown': 59}. How each step found its target: {'fast': 0, 'text': 0, 'visual': 0, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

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
| dev5-V1 | unknown | actions sent, nothing verified | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
| dev5-V14 | unknown | actions sent, nothing verified | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
| dev5-M2 | unknown | actions sent, nothing verified | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
