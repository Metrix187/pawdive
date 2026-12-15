# Task eval: dev set, hybrid mode

2026-12-15T06:20:40Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `cc1eb0deca3d4521a7d4`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 50/51 |  |  |  |
| accessible fast path | 15/15 | 81.6 | 221.4 | 679.9 |
| visual only | 18/19 | 566.8 | 684.6 | 1007.6 |
| gestures (drag, right-click, double-click, hover) | 7/7 | 557.3 | 878.5 | 954.8 |
| multi-step | 10/10 | 118.6 | 806.4 | 1088.4 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **1**. Agent verdicts: {'success': 26, 'unconfirmed': 25}. How each step found its target: {'fast': 35, 'text': 10, 'visual': 24, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| dev2-V2 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.icons.ico_paw': True} | {'canvas.distractor_hits': 1} |
