# Task eval: dev set, hybrid mode

2026-12-17T06:45:01Z · qwen3vl-2b-q4-lean · evidence: hardware-measured · source `f582b715121222f8dfc6`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 62/62 |  |  |  |
| accessible fast path | 15/15 | 125.4 | 293.0 | 820.4 |
| visual only | 24/24 | 747.4 | 912.9 | 1134.1 |
| gestures (drag, right-click, double-click, hover) | 12/12 | 682.8 | 843.8 | 1523.1 |
| multi-step | 11/11 | 184.8 | 1152.7 | 1769.6 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **0**. Agent verdicts: {'success': 27, 'unconfirmed': 35}. How each step found its target: {'fast': 36, 'text': 11, 'visual': 34, 'noop': 0} (fast = accessibility, text = label read off the screen, visual = the model).
