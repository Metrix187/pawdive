# Task eval: blind set, hybrid mode

2026-12-15T20:10:32Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `d420f51d8ac5d712bf5e`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 50/51 |  |  |  |
| accessible fast path | 12/12 | 108.6 | 259.1 | 889.3 |
| visual only | 16/17 | 945.1 | 1053.4 | 2525.6 |
| gestures (drag, right-click, double-click, hover) | 14/14 | 804.5 | 1057.4 | 2023.4 |
| multi-step | 8/8 | 133.5 | 855.7 | 1936.6 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **1**. Agent verdicts: {'success': 20, 'unconfirmed': 31}. How each step found its target: {'fast': 29, 'text': 6, 'visual': 30, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| blind0-V8 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.color': 'sw_blue'} | {'canvas.distractor_hits': 1} |
