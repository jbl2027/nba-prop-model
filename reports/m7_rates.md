# Milestone 7: LightGBM component rates on Milestone 6 minutes

MAE; lower is better. Baseline to beat = tuned structural (structural minutes x tuned structural rates). Minutes buckets = structural projected minutes. Each test season fit on all earlier seasons; rounds per component by early stopping on the last training season x1.1: {"2023-24": {"fg2a": 223, "fg2m": 183, "fg3a": 236, "fg3m": 198, "oreb": 132, "dreb": 143, "ast": 182, "stl": 122, "tov": 136}, "2024-25": {"fg2a": 276, "fg2m": 225, "fg3a": 239, "fg3m": 222, "oreb": 221, "dreb": 199, "ast": 222, "stl": 110, "tov": 162}, "2025-26": {"fg2a": 223, "fg2m": 223, "fg3a": 232, "fg3m": 244, "oreb": 154, "dreb": 251, "ast": 214, "stl": 145, "tov": 213}}

## Validation 2022-23 (fit 2021-22): per component objective and blend toward the structural rate

M7 rate = (1 - lambda) x tuned structural rate + lambda x LightGBM rate; lambda = 0 keeps the structural rate. Chosen by the component's count MAE (structural minutes) on 2022-23 only.

| component | structural (lambda 0) | best L2 | best Poisson | chosen |
|---|---|---|---|---|
| fg2a | 2.0622 | 2.0308 (lambda 1) | 2.0288 (lambda 1) | poisson, lambda 1 |
| fg2m | 1.4296 | 1.4267 (lambda 0.5) | 1.4248 (lambda 0.5) | poisson, lambda 0.5 |
| fg3a | 1.4406 | 1.4366 (lambda 0.5) | 1.4296 (lambda 0.75) | poisson, lambda 0.75 |
| fg3m | 0.8597 | 0.8597 (lambda 0) | 0.8568 (lambda 0.5) | poisson, lambda 0.5 |
| fta | 1.6201 | 1.6201 (lambda 0) | 1.6201 (lambda 0) | regression, lambda 0 |
| ftm | 1.3400 | 1.3400 (lambda 0) | 1.3400 (lambda 0) | regression, lambda 0 |
| oreb | 0.8302 | 0.8302 (lambda 0) | 0.8300 (lambda 0.25) | poisson, lambda 0.25 |
| dreb | 1.5752 | 1.5728 (lambda 0.5) | 1.5724 (lambda 0.5) | poisson, lambda 0.5 |
| ast | 1.2873 | 1.2841 (lambda 0.25) | 1.2823 (lambda 0.5) | poisson, lambda 0.5 |
| stl | 0.6781 | 0.6781 (lambda 0) | 0.6772 (lambda 0.75) | poisson, lambda 0.75 |
| blk | 0.5056 | 0.5056 (lambda 0) | 0.5056 (lambda 0) | regression, lambda 0 |
| tov | 0.8848 | 0.8781 (lambda 0.75) | 0.8767 (lambda 1) | poisson, lambda 1 |

## 2023-24 (test), all graded player-games

| method | n | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA | P+R | P+A | R+A |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tuned structural | 27,527 | 4.506 | 1.862 | 1.325 | 0.853 | 0.669 | **0.525** | 0.862 | 5.968 | 5.474 | 4.969 | 2.567 |
| M6 x structural | 27,527 | 4.454 | 1.836 | 1.317 | 0.850 | 0.667 | 0.526 | 0.858 | 5.854 | 5.381 | 4.898 | 2.526 |
| M7 (M6 x LightGBM rates) | 27,527 | **4.439** | **1.833** | **1.309** | **0.848** | **0.667** | 0.526 | **0.850** | **5.825** | **5.363** | **4.873** | **2.518** |

**2023-24 by minutes bucket** (PTS / REB / AST / 3PM / PRA)

| bucket | n | tuned structural | M6 x structural | M7 |
|---|---|---|---|---|
| < 15 | 6,790 | 3.08 / 1.45 / 0.84 / 0.52 / 4.46 | 3.01 / 1.39 / 0.83 / 0.52 / 4.29 | **3.00 / 1.39 / 0.83 / 0.52 / 4.28** |
| 15-24 | 7,411 | 4.15 / 1.82 / 1.21 / 0.78 / 5.68 | 4.07 / 1.79 / 1.19 / 0.78 / 5.54 | **4.06 / 1.79 / 1.18 / 0.78 / 5.52** |
| 24-32 | 7,576 | 5.01 / 2.04 / 1.48 / 0.99 / 6.48 | 4.96 / 2.02 / 1.47 / 0.98 / 6.38 | **4.96 / 2.02 / 1.47 / 0.98 / 6.36** |
| 32+ | 5,750 | 6.00 / 2.18 / 1.85 / 1.16 / 7.44 | 5.98 / 2.17 / 1.85 / 1.16 / 7.41 | **5.94 / 2.16 / 1.84 / 1.15 / 7.33** |
| 24+ | 13,326 | 5.43 / 2.10 / 1.64 / 1.06 / 6.90 | 5.40 / 2.08 / 1.64 / 1.06 / 6.82 | **5.38 / 2.08 / 1.63 / 1.06 / 6.78** |

## 2024-25 (test), all graded player-games

| method | n | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA | P+R | P+A | R+A |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tuned structural | 27,585 | 4.584 | 1.896 | 1.327 | 0.891 | 0.708 | **0.513** | 0.877 | 6.034 | 5.538 | 5.048 | 2.612 |
| M6 x structural | 27,585 | 4.505 | 1.865 | 1.314 | 0.886 | 0.705 | 0.514 | 0.872 | 5.869 | 5.406 | 4.940 | 2.556 |
| M7 (M6 x LightGBM rates) | 27,585 | **4.489** | **1.863** | **1.309** | **0.886** | **0.704** | 0.514 | **0.864** | **5.838** | **5.386** | **4.912** | **2.548** |

**2024-25 by minutes bucket** (PTS / REB / AST / 3PM / PRA)

| bucket | n | tuned structural | M6 x structural | M7 |
|---|---|---|---|---|
| < 15 | 6,548 | 3.16 / 1.51 / 0.85 / 0.55 / 4.62 | 3.04 / 1.44 / 0.83 / 0.54 / 4.36 | **3.03 / 1.44 / 0.82 / 0.54 / 4.35** |
| 15-24 | 7,697 | 4.28 / 1.89 / 1.22 / 0.83 / 5.90 | 4.17 / 1.85 / 1.19 / 0.82 / 5.68 | **4.15 / 1.85 / 1.19 / 0.82 / 5.66** |
| 24-32 | 7,991 | 5.07 / 2.03 / 1.46 / 1.03 / 6.46 | 5.04 / 2.02 / 1.46 / 1.03 / 6.37 | **5.03 / 2.02 / 1.46 / 1.03 / 6.34** |
| 32+ | 5,349 | 6.03 / 2.17 / 1.87 / 1.19 / 7.31 | 5.99 / 2.17 / 1.87 / 1.19 / 7.24 | **5.94 / 2.16 / 1.86 / 1.19 / 7.17** |
| 24+ | 13,340 | 5.46 / 2.09 / 1.62 / 1.09 / 6.80 | 5.42 / 2.08 / 1.62 / 1.09 / 6.72 | **5.40 / 2.08 / 1.62 / 1.10 / 6.67** |

## 2025-26 (test), all graded player-games

| method | n | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA | P+R | P+A | R+A |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tuned structural | 28,028 | 4.543 | 1.872 | 1.330 | 0.883 | 0.716 | 0.505 | 0.888 | 5.987 | 5.479 | 5.018 | 2.581 |
| M6 x structural | 28,028 | 4.456 | 1.840 | 1.316 | 0.878 | **0.712** | **0.505** | 0.881 | 5.805 | 5.337 | 4.898 | 2.523 |
| M7 (M6 x LightGBM rates) | 28,028 | **4.437** | **1.836** | **1.311** | **0.876** | 0.714 | **0.505** | **0.874** | **5.770** | **5.314** | **4.866** | **2.514** |

**2025-26 by minutes bucket** (PTS / REB / AST / 3PM / PRA)

| bucket | n | tuned structural | M6 x structural | M7 |
|---|---|---|---|---|
| < 15 | 6,433 | 3.16 / 1.51 / 0.87 / 0.57 / 4.65 | 3.02 / 1.44 / 0.83 / 0.56 / 4.33 | **3.01 / 1.44 / 0.84 / 0.55 / 4.32** |
| 15-24 | 8,492 | 4.30 / 1.85 / 1.22 / 0.83 / 5.82 | 4.18 / 1.82 / 1.20 / 0.82 / 5.61 | **4.16 / 1.82 / 1.20 / 0.82 / 5.58** |
| 24-32 | 8,789 | 5.10 / 2.03 / 1.52 / 1.02 / 6.51 | 5.05 / 2.02 / 1.51 / 1.02 / 6.39 | **5.03 / 2.01 / 1.51 / 1.02 / 6.35** |
| 32+ | 4,314 | 5.96 / 2.12 / 1.86 / 1.18 / 7.25 | 5.93 / 2.11 / 1.86 / 1.17 / 7.21 | **5.89 / 2.10 / 1.84 / 1.17 / 7.13** |
| 24+ | 13,103 | 5.38 / 2.06 / 1.63 / 1.07 / 6.75 | 5.34 / 2.05 / 1.63 / 1.07 / 6.66 | **5.32 / 2.04 / 1.62 / 1.07 / 6.61** |

## Checks

| stat | M7 beats tuned structural in every test season | M7 by season | spec target |
|---|---|---|---|
| PTS | yes | 4.439 / 4.489 / 4.437 | 4.45 |
| REB | yes | 1.833 / 1.863 / 1.836 | 1.84 |
| AST | yes | 1.309 / 1.309 / 1.311 | 1.3 |
| 3PM | yes | 0.848 / 0.886 / 0.876 | 0.84 |
| STL | yes | 0.667 / 0.704 / 0.714 |  |
| BLK | **no** | 0.526 / 0.514 / 0.505 |  |
| TOV | yes | 0.850 / 0.864 / 0.874 |  |
| PRA | yes | 5.825 / 5.838 / 5.770 |  |
| P+R | yes | 5.363 / 5.386 / 5.314 |  |
| P+A | yes | 4.873 / 4.912 / 4.866 |  |
| R+A | yes | 2.518 / 2.548 / 2.514 |  |

**Beats the tuned structural baseline in every test season on every stat: no.**
