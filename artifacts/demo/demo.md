# Demo run

| step | command | agent said | fixture agrees | total ms |
|---|---|---|---|---|
| typed, accessible fast path | turn on Enable notifications | success | yes | 159.8 |
| typed, text entry | type hello from pawdive into the Note field | success | yes | 416.1 |
| typed, visual only (no accessibility info) | click the star icon | unconfirmed | yes | 1884.1 |
| typed, multi-step mixed | select High then click the Turbo chip and click Apply | unconfirmed | yes | 2413.7 |
| spoken (synthetic wav, streaming recogniser) | open the view menu and choose compact mode | success | yes | 599.4 |
| stop mid-typing, then rearm | (stop hotkey path) | stopped | yes |  |
