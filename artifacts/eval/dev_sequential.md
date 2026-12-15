# Task eval: dev set, sequential mode

2026-12-15T01:11:44Z · qwen3vl-2b-q4 · evidence: hardware-measured · source `48e3429ea719f71314ba`

| slice | passed | first action p50 ms | total p50 ms | total p95 ms |
|---|---|---|---|---|
| all | 33/40 |  |  |  |
| accessible fast path | 12/15 | 973.3 | 1628.4 | 3093.1 |
| visual only | 15/17 | 974.1 | 1479.3 | 1789.2 |
| multi-step | 6/8 | 1151.9 | 3128.6 | 4531.7 |

Success is judged by the fixture's own state: the change must be exactly the expected one. Agent said "verified" and was wrong: **0**. Agent said "clicked where the model pointed, can't confirm" and the click was on the wrong thing: **0**. Agent verdicts: {'failed': 3, 'unknown': 37}.

## Failures

| task | agent said | detail | missing | extra |
|---|---|---|---|---|
| dev0-F5 | failed | a step could not be carried out | {'text.txt_note': 'hello world'} | {} |
| dev1-F3 | unknown | actions sent, nothing verified | {'checks.chk_autosave': False} | {} |
| dev1-M3 | failed | a step could not be carried out | {'text.txt_name': 'soft paws', 'buttons.btn_save_draft': 1} | {} |
| dev2-V1 | unknown | actions sent, nothing verified | {'canvas.icons.ico_star': True} | {'canvas.distractor_hits': 1} |
| dev2-V2 | unknown | actions sent, nothing verified | {'canvas.icons.ico_paw': True} | {'canvas.distractor_hits': 1} |
| dev2-M6 | unknown | actions sent, nothing verified | {'checks.chk_bottom': True} | {'canvas.distractor_hits': 1} |
| dev3-F13 | failed | a step could not be carried out | {'text.txt_name': 'soft paws'} | {} |
