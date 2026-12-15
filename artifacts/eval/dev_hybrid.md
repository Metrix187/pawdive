# Task eval: dev set, hybrid mode

2026-12-15T18:49:52Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `d420f51d8ac5d712bf5e`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 62/62 |  |  |  |
| accessible fast path | 15/15 | 121.3 | 265.4 | 810.6 |
| visual only | 24/24 | 831.0 | 956.3 | 1132.2 |
| gestures (drag, right-click, double-click, hover) | 12/12 | 685.2 | 982.2 | 1333.1 |
| multi-step | 11/11 | 208.2 | 1087.1 | 1529.1 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **0**. Agent verdicts: {'success': 27, 'unconfirmed': 35}. How each step found its target: {'fast': 36, 'text': 11, 'visual': 34, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).
