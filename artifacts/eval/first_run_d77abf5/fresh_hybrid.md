# Task eval: fresh set, hybrid mode

2026-12-15T06:06:11Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `08a511089a1306fceef7`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 45/48 |  |  |  |
| accessible fast path | 12/12 | 89.0 | 216.4 | 820.8 |
| visual only | 14/15 | 564.1 | 684.3 | 1598.5 |
| gestures (drag, right-click, double-click, hover) | 13/14 | 565.0 | 822.8 | 2494.4 |
| multi-step | 6/7 | 128.8 | 611.1 | 1686.2 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **2**. Agent verdicts: {'success': 24, 'unconfirmed': 23, 'unknown': 1}. How each step found its target: {'fast': 29, 'text': 9, 'visual': 23, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| fresh2-V1 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
| fresh2-G4 | unknown | done, but at least one step could not be verified | {'canvas.slider': 'high'} | {} |
| fresh2-M2 | unconfirmed | done. the screen changed where we aimed, which shows the action did so | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
