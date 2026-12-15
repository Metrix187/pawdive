# Task eval: held set, hybrid mode

2026-12-15T01:34:56Z · qwen3vl-2b-q4 · evidence: hardware-measured · source `48e3429ea719f71314ba`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 29/30 |  |  |  |
| accessible fast path | 12/12 | 82.4 | 237.0 | 615.3 |
| visual only | 11/12 | 1690.0 | 1806.8 | 2115.4 |
| multi-step | 6/6 | 85.8 | 660.8 | 3647.4 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **1**. Agent verdicts: {'success': 16, 'unconfirmed': 14}.

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| held1-V2 | unconfirmed | done. the screen changed where the model pointed, which shows the clic | {'canvas.icons.ico_paw': True} | {'canvas.distractor_hits': 1} |
