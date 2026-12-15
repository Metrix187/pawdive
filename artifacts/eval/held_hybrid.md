# Task eval: held set, hybrid mode

2026-12-15T06:44:26Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `cc1eb0deca3d4521a7d4`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 29/30 |  |  |  |
| accessible fast path | 12/12 | 75.1 | 221.4 | 621.0 |
| visual only | 11/12 | 635.7 | 753.3 | 1544.9 |
| multi-step | 6/6 | 85.3 | 622.1 | 1605.3 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **1**. Agent verdicts: {'success': 16, 'unconfirmed': 14}. How each step found its target: {'fast': 27, 'text': 1, 'visual': 14, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| held1-V2 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.icons.ico_paw': True} | {'canvas.distractor_hits': 1} |
