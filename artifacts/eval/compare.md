# Sequential baseline vs hybrid (dev task set)

Same 62 dev tasks, same model (qwen3vl-2b-q4-lean), same gate and executor. Sequential = screenshot, block on the model, act, fixed 0.5 s sleep, no accessibility path, no verification. Hybrid = accessibility fast path where it can, model only where it must, change-driven verification.

| slice | sequential pass | hybrid pass | seq first action p50 ms | hybrid first action p50 ms | seq total p50 ms | hybrid total p50 ms |
|---|---|---|---|---|---|---|
| accessible fast path | 12/15 | 15/15 | 1098.2 | 121.3 | 1763.8 | 265.4 |
| visual only | 20/24 | 24/24 | 1130.2 | 831.0 | 1638.3 | 956.3 |
| multi-step | 8/11 | 11/11 | 1220.6 | 208.2 | 3233.6 | 1087.1 |

Totals: sequential 52/62, hybrid 62/62. Model calls: sequential 80, hybrid 34. Sequential totals include its fixed sleeps, which is the point: that's what waiting blindly costs. Sequential never verifies, so it reports every task as unverified.
