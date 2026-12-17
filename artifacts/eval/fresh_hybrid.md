# Task eval: fresh set, hybrid mode

2026-12-17T02:14:09Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `a187e9d416a30c8cda33`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 47/48 |  |  |  |
| accessible fast path | 12/12 | 89.0 | 224.8 | 750.3 |
| visual only | 15/15 | 579.0 | 687.0 | 1658.5 |
| gestures (drag, right-click, double-click, hover) | 13/14 | 626.8 | 875.8 | 2557.5 |
| multi-step | 7/7 | 130.8 | 823.1 | 2007.5 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **0**. Agent verdicts: {'success': 24, 'unconfirmed': 23, 'unknown': 1}. How each step found its target: {'fast': 29, 'text': 9, 'visual': 23, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| fresh2-G4 | unknown | done, but at least one step could not be verified | {'canvas.slider': 'high'} | {} |
