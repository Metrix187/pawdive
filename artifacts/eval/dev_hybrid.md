# Task eval: dev set, hybrid mode

2026-12-17T01:48:20Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `a187e9d416a30c8cda33`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 62/62 |  |  |  |
| accessible fast path | 15/15 | 84.7 | 241.8 | 690.0 |
| visual only | 24/24 | 629.8 | 746.6 | 1011.0 |
| gestures (drag, right-click, double-click, hover) | 12/12 | 567.0 | 817.7 | 1087.8 |
| multi-step | 11/11 | 141.8 | 947.3 | 1352.7 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **0**. Agent verdicts: {'success': 27, 'unconfirmed': 35}. How each step found its target: {'fast': 36, 'text': 11, 'visual': 34, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).
