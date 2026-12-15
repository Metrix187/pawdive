# Sequential baseline vs hybrid (dev task set)

Same 51 dev tasks, same model (qwen3vl-2b-q4-lean), same gate and executor. Sequential = screenshot, block on the model, act, fixed 0.5 s sleep, no accessibility path, no verification. Hybrid = accessibility fast path where it can, model only where it must, change-driven verification.

| slice | sequential pass | hybrid pass | seq first action p50 ms | hybrid first action p50 ms | seq total p50 ms | hybrid total p50 ms |
|---|---|---|---|---|---|---|
| accessible fast path | 12/15 | 15/15 | 954.8 | 81.6 | 1579.9 | 221.4 |
| visual only | 17/19 | 18/19 | 919.9 | 566.8 | 1435.1 | 684.6 |
| multi-step | 8/10 | 10/10 | 1155.4 | 118.6 | 3060.3 | 806.4 |

Totals: sequential 44/51, hybrid 50/51. Model calls: sequential 67, hybrid 24. Sequential totals include its fixed sleeps, which is the point: that's what waiting blindly costs. Sequential never verifies, so it reports every task as unverified.
