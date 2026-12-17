# Task eval: held set, hybrid mode

2026-12-17T07:38:29Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `f582b715121222f8dfc6`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 29/30 |  |  |  |
| accessible fast path | 12/12 | 128.3 | 287.8 | 730.0 |
| visual only | 11/12 | 936.6 | 1055.8 | 1682.7 |
| multi-step | 6/6 | 127.1 | 933.3 | 2063.7 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **1**. Agent verdicts: {'success': 16, 'unconfirmed': 14}. How each step found its target: {'fast': 27, 'text': 1, 'visual': 14, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| held1-V2 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.icons.ico_paw': True} | {'canvas.distractor_hits': 1} |
