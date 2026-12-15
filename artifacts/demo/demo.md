# Demo run

| step | command | agent said | fixture agrees | total ms |
|---|---|---|---|---|
| typed, accessible fast path | turn on Enable notifications | success | yes | 306.0 |
| typed, text entry | type hello from pawdive into the Note field | success | yes | 686.2 |
| typed, visual only (no accessibility info) | click the star icon | unconfirmed | yes | 543.6 |
| typed, multi-step mixed | select High then click the Turbo chip and click Apply | success | yes | 1082.3 |
| spoken (synthetic wav, streaming recogniser) | open the view menu and choose compact mode | success | yes | 858.7 |
| stop mid-typing, then rearm | (stop hotkey path) | stopped | yes |  |
