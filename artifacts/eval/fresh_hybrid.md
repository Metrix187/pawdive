# Task eval: fresh set, hybrid mode

2026-12-15T06:45:41Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `cc1eb0deca3d4521a7d4`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 45/48 |  |  |  |
| accessible fast path | 12/12 | 81.1 | 215.5 | 817.1 |
| visual only | 14/15 | 630.1 | 753.7 | 1599.9 |
| gestures (drag, right-click, double-click, hover) | 13/14 | 626.9 | 822.7 | 2693.4 |
| multi-step | 6/7 | 128.9 | 559.9 | 1862.4 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **2**. Agent verdicts: {'success': 24, 'unconfirmed': 23, 'unknown': 1}. How each step found its target: {'fast': 29, 'text': 9, 'visual': 23, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| fresh2-V1 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
| fresh2-G4 | unknown | done, but at least one step could not be verified | {'canvas.slider': 'high'} | {} |
| fresh2-M2 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
