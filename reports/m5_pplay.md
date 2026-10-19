# Milestone 5: injury status -> P(play), logistic, walk-forward

Population: box-listed players + players on the as-of report (last report <= tip - 60 min), DQ team-games excluded; 559 report rows without an NBA id left out. Outcome: appeared (min > 0). Model for season S fit on all earlier seasons (2022-23 fit on 2021-22 = tuning reference). EV error = MAE of P(play) x structural projection vs actual (0 if he did not appear). Lower is better.

## 2023-24 (test)

| P(play) | n | appeared | Brier | EV PTS | EV PRA |
|---|---|---|---|---|---|
| Listed: placeholder (0.93/0.55/0.08/0, Available 1) | 13,098 | 0.172 | 0.0533 | 1.341 | 1.974 |
| Listed: last-10-active-games share (ignores status) | 13,098 | 0.172 | 0.4704 | 6.183 | 9.817 |
| Listed: logistic (this milestone) | 13,098 | 0.172 | 0.0379 | 1.260 | 1.835 |
| Not listed: last-10-active-games share (both systems) | 31,552 | 0.819 | 0.1028 | 4.004 | 5.482 |
| All: current (placeholder + share) | 44,650 | 0.629 | 0.0883 | 3.223 | 4.453 |
| All: new (logistic + share) | 44,650 | 0.629 | 0.0837 | 3.199 | 4.412 |

| status | n | appeared | placeholder | logistic mean | Brier placeholder → logistic |
|---|---|---|---|---|---|
| Available | 1,409 | 0.785 | 1.00 | 0.792 | 0.2150 → 0.1158 |
| Probable | 421 | 0.933 | 0.93 | 0.924 | 0.0621 → 0.0582 |
| Questionable | 1,440 | 0.515 | 0.55 | 0.491 | 0.2510 → 0.2097 |
| Doubtful | 152 | 0.007 | 0.08 | 0.025 | 0.0119 → 0.0069 |
| Out | 9,676 | 0.001 | 0.00 | 0.001 | 0.0006 → 0.0006 |

## 2024-25 (test)

| P(play) | n | appeared | Brier | EV PTS | EV PRA |
|---|---|---|---|---|---|
| Listed: placeholder (0.93/0.55/0.08/0, Available 1) | 14,244 | 0.165 | 0.0445 | 1.301 | 1.878 |
| Listed: last-10-active-games share (ignores status) | 14,244 | 0.165 | 0.4719 | 6.474 | 10.152 |
| Listed: logistic (this milestone) | 14,244 | 0.165 | 0.0364 | 1.254 | 1.802 |
| Not listed: last-10-active-games share (both systems) | 31,136 | 0.829 | 0.1028 | 4.118 | 5.625 |
| All: current (placeholder + share) | 45,380 | 0.620 | 0.0845 | 3.234 | 4.449 |
| All: new (logistic + share) | 45,380 | 0.620 | 0.0819 | 3.219 | 4.425 |

| status | n | appeared | placeholder | logistic mean | Brier placeholder → logistic |
|---|---|---|---|---|---|
| Available | 1,477 | 0.840 | 1.00 | 0.813 | 0.1598 → 0.0991 |
| Probable | 512 | 0.893 | 0.93 | 0.928 | 0.0973 → 0.0859 |
| Questionable | 1,319 | 0.489 | 0.55 | 0.518 | 0.2536 → 0.2392 |
| Doubtful | 186 | 0.016 | 0.08 | 0.019 | 0.0199 → 0.0159 |
| Out | 10,750 | 0.001 | 0.00 | 0.001 | 0.0009 → 0.0009 |

## 2025-26 (test)

| P(play) | n | appeared | Brier | EV PTS | EV PRA |
|---|---|---|---|---|---|
| Listed: placeholder (0.93/0.55/0.08/0, Available 1) | 13,997 | 0.169 | 0.0349 | 1.123 | 1.574 |
| Listed: last-10-active-games share (ignores status) | 13,997 | 0.169 | 0.5011 | 7.185 | 11.284 |
| Listed: logistic (this milestone) | 13,997 | 0.169 | 0.0269 | 1.085 | 1.528 |
| Not listed: last-10-active-games share (both systems) | 30,925 | 0.849 | 0.0958 | 4.170 | 5.692 |
| All: current (placeholder + share) | 44,922 | 0.637 | 0.0768 | 3.221 | 4.409 |
| All: new (logistic + share) | 44,922 | 0.637 | 0.0743 | 3.209 | 4.394 |

| status | n | appeared | placeholder | logistic mean | Brier placeholder → logistic |
|---|---|---|---|---|---|
| Available | 1,965 | 0.855 | 1.00 | 0.822 | 0.1450 → 0.0951 |
| Probable | 285 | 0.940 | 0.93 | 0.906 | 0.0562 → 0.0626 |
| Questionable | 749 | 0.558 | 0.55 | 0.503 | 0.2467 → 0.2262 |
| Doubtful | 110 | 0.000 | 0.08 | 0.017 | 0.0064 → 0.0003 |
| Out | 10,888 | 0.000 | 0.00 | 0.001 | 0.0002 → 0.0002 |

## Fitted table (model fit on 2021-26, for use from 2026-27)

Main cells (n >= 30 observations); the full table is in reference/pplay_model.json.

| status | mpg ≥ 20 | reason | days listed | P(play) | observed | n |
|---|---|---|---|---|---|---|
| Available | no | injury | 0 | 0.686 | 0.700 | 1,003 |
| Available | no | injury | 1-2 | 0.772 | 0.779 | 113 |
| Available | no | injury | 3-6 | 0.807 | 0.789 | 109 |
| Available | no | injury | 7+ | 0.744 | 0.687 | 179 |
| Available | no | rest | 0 | 0.711 | 0.800 | 30 |
| Available | no | other | 0 | 0.447 | 0.435 | 1,287 |
| Available | no | other | 1-2 | 0.556 | 0.533 | 90 |
| Available | no | other | 3-6 | 0.607 | 0.630 | 46 |
| Available | yes | injury | 0 | 0.982 | 0.979 | 2,442 |
| Available | yes | injury | 1-2 | 0.988 | 0.991 | 324 |
| Available | yes | injury | 3-6 | 0.991 | 0.994 | 314 |
| Available | yes | injury | 7+ | 0.987 | 1.000 | 341 |
| Available | yes | rest | 0 | 0.984 | 0.983 | 121 |
| Available | yes | other | 0 | 0.953 | 0.966 | 358 |
| Available | yes | other | 1-2 | 0.969 | 0.980 | 51 |
| Probable | no | injury | 0 | 0.805 | 0.796 | 338 |
| Probable | no | injury | 1-2 | 0.823 | 0.882 | 34 |
| Probable | yes | injury | 0 | 0.963 | 0.961 | 1,072 |
| Probable | yes | injury | 1-2 | 0.967 | 0.972 | 142 |
| Probable | yes | injury | 3-6 | 0.964 | 0.966 | 116 |
| Probable | yes | injury | 7+ | 0.968 | 0.992 | 128 |
| Probable | yes | rest | 0 | 0.968 | 0.968 | 62 |
| Questionable | no | injury | 0 | 0.410 | 0.415 | 973 |
| Questionable | no | injury | 1-2 | 0.473 | 0.466 | 163 |
| Questionable | no | injury | 3-6 | 0.497 | 0.473 | 110 |
| Questionable | no | injury | 7+ | 0.508 | 0.500 | 46 |
| Questionable | no | other | 0 | 0.151 | 0.221 | 235 |
| Questionable | no | other | 1-2 | 0.186 | 0.180 | 61 |
| Questionable | no | other | 3-6 | 0.201 | 0.117 | 77 |
| Questionable | no | other | 7+ | 0.209 | 0.146 | 253 |
| Questionable | yes | injury | 0 | 0.588 | 0.579 | 2,780 |
| Questionable | yes | injury | 1-2 | 0.647 | 0.646 | 560 |
| Questionable | yes | injury | 3-6 | 0.669 | 0.692 | 373 |
| Questionable | yes | injury | 7+ | 0.679 | 0.761 | 205 |
| Questionable | yes | rest | 0 | 0.635 | 0.590 | 122 |
| Doubtful | no | injury | 0 | 0.016 | 0.020 | 152 |
| Doubtful | no | other | 0 | 0.009 | 0.000 | 41 |
| Doubtful | yes | injury | 0 | 0.018 | 0.022 | 364 |
| Doubtful | yes | injury | 1-2 | 0.010 | 0.000 | 40 |
| Out | no | injury | 0 | 0.000 | 0.000 | 1,774 |
| Out | no | injury | 1-2 | 0.000 | 0.000 | 906 |
| Out | no | injury | 3-6 | 0.000 | 0.001 | 1,503 |
| Out | no | injury | 7+ | 0.000 | 0.000 | 8,120 |
| Out | no | rest | 0 | 0.000 | 0.000 | 141 |
| Out | no | rest | 3-6 | 0.000 | 0.000 | 41 |
| Out | no | rest | 7+ | 0.000 | 0.000 | 199 |
| Out | no | other | 0 | 0.003 | 0.004 | 3,292 |
| Out | no | other | 1-2 | 0.003 | 0.003 | 1,823 |
| Out | no | other | 3-6 | 0.002 | 0.002 | 2,693 |
| Out | no | other | 7+ | 0.002 | 0.002 | 7,426 |
| Out | yes | injury | 0 | 0.000 | 0.000 | 3,896 |
| Out | yes | injury | 1-2 | 0.000 | 0.000 | 1,782 |
| Out | yes | injury | 3-6 | 0.000 | 0.000 | 2,703 |
| Out | yes | injury | 7+ | 0.000 | 0.000 | 11,356 |
| Out | yes | rest | 0 | 0.000 | 0.000 | 805 |
| Out | yes | rest | 1-2 | 0.000 | 0.000 | 82 |
| Out | yes | rest | 3-6 | 0.000 | 0.000 | 106 |
| Out | yes | rest | 7+ | 0.000 | 0.000 | 307 |
| Out | yes | other | 0 | 0.001 | 0.000 | 361 |
| Out | yes | other | 1-2 | 0.001 | 0.000 | 145 |
| Out | yes | other | 3-6 | 0.000 | 0.000 | 125 |
| Out | yes | other | 7+ | 0.000 | 0.000 | 387 |
