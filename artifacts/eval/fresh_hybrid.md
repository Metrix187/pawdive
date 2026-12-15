# Task eval: fresh set, hybrid mode

2026-12-15T20:00:57Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `d420f51d8ac5d712bf5e`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 47/48 |  |  |  |
| accessible fast path | 12/12 | 114.6 | 290.8 | 857.8 |
| visual only | 15/15 | 833.7 | 958.1 | 1812.6 |
| gestures (drag, right-click, double-click, hover) | 13/14 | 697.0 | 999.5 | 2735.5 |
| multi-step | 7/7 | 127.4 | 833.3 | 2130.0 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **0**. Agent verdicts: {'success': 24, 'unconfirmed': 23, 'unknown': 1}. How each step found its target: {'fast': 29, 'text': 9, 'visual': 23, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| fresh2-G4 | unknown | done, but at least one step could not be verified | {'canvas.slider': 'high'} | {} |
