# Sequential baseline vs hybrid (dev task set)

Same 40 dev tasks, same model (qwen3vl-2b-q4), same gate and executor. Sequential = screenshot, block on the model, act, fixed 0.5 s sleep, no accessibility path, no verification. Hybrid = accessibility fast path where it can, model only where it must, change-driven verification.

| slice | sequential pass | hybrid pass | seq first action p50 ms | hybrid first action p50 ms | seq total p50 ms | hybrid total p50 ms |
|---|---|---|---|---|---|---|
| accessible fast path | 12/15 | 15/15 | 973.3 | 83.8 | 1628.4 | 263.1 |
| visual only | 15/17 | 16/17 | 974.1 | 1690.2 | 1479.3 | 1823.1 |
| multi-step | 6/8 | 8/8 | 1151.9 | 119.1 | 3128.6 | 809.7 |

Totals: sequential 33/40, hybrid 39/40. Model calls: sequential 52, hybrid 46. Sequential totals include its fixed sleeps, which is the point: that's what waiting blindly costs. Sequential never verifies, so it reports every task as unverified.
