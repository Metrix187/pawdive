# Sequential baseline vs hybrid (dev task set)

Same 62 dev tasks, same model (qwen3vl-2b-q4-lean), same gate and executor. Sequential = screenshot, block on the model, act, fixed 0.5 s sleep, no accessibility path, no verification. Hybrid = accessibility fast path where it can, model only where it must, change-driven verification.

| slice | sequential pass | hybrid pass | seq first action p50 ms | hybrid first action p50 ms | seq total p50 ms | hybrid total p50 ms |
|---|---|---|---|---|---|---|
| accessible fast path | 12/15 | 15/15 | 913.5 | 84.7 | 1584.8 | 241.8 |
| visual only | 20/24 | 24/24 | 1156.1 | 629.8 | 1661.3 | 746.6 |
| multi-step | 8/11 | 11/11 | 928.7 | 141.8 | 2885.7 | 947.3 |

Totals: sequential 52/62, hybrid 62/62. Model calls: sequential 80, hybrid 34. Sequential totals include its fixed sleeps, which is the point: that's what waiting blindly costs. Sequential never verifies, so it reports every task as unverified.
