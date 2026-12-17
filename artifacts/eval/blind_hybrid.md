# Task eval: blind set, hybrid mode

2026-12-17T02:15:34Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `a187e9d416a30c8cda33`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 50/51 |  |  |  |
| accessible fast path | 12/12 | 78.8 | 222.8 | 688.8 |
| visual only | 16/17 | 816.4 | 930.3 | 2151.1 |
| gestures (drag, right-click, double-click, hover) | 14/14 | 576.9 | 948.9 | 1861.5 |
| multi-step | 8/8 | 85.9 | 622.1 | 1936.5 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **1**. Agent verdicts: {'success': 20, 'unconfirmed': 31}. How each step found its target: {'fast': 29, 'text': 6, 'visual': 30, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| blind0-V8 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.color': 'sw_blue'} | {'canvas.distractor_hits': 1} |
