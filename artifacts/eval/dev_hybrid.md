# Task eval: dev set, hybrid mode

2026-12-15T01:09:20Z · qwen3vl-2b-q4 · evidence: hardware-measured · source `48e3429ea719f71314ba`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 39/40 |  |  |  |
| accessible fast path | 15/15 | 83.8 | 263.1 | 685.8 |
| visual only | 16/17 | 1690.2 | 1823.1 | 2318.8 |
| multi-step | 8/8 | 119.1 | 809.7 | 4014.4 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **1**. Agent verdicts: {'success': 19, 'unconfirmed': 21}.

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| dev2-V2 | unconfirmed | done. the screen changed where the model pointed, which shows the clic | {'canvas.icons.ico_paw': True} | {'canvas.distractor_hits': 1} |
