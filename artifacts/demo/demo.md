# Demo run

| step | command | agent said | fixture agrees | total ms |
|---|---|---|---|---|
| typed, accessible fast path | turn on Enable notifications | success | yes | 242.2 |
| typed, text entry | type hello from pawdive into the Note field | success | yes | 548.0 |
| typed, visual only (no accessibility info) | click the star icon | unconfirmed | yes | 412.7 |
| typed, multi-step mixed | select High then click the Turbo chip and click Apply | success | yes | 1019.5 |
| spoken (synthetic wav, streaming recogniser) | open the view menu and choose compact mode | success | yes | 851.7 |
| stop mid-typing, then rearm | (stop hotkey path) | stopped | yes |  |
