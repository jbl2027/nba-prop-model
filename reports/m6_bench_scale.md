# BENCH_SCALE_DOWN on Milestone 6 minutes

Conditional MAE of players who played (active population, P(play) = active-games share, M6 minutes x tuned structural rates). Rule (fixed in advance, 2022-23 only): keep if scaling lowers PTS, REB, AST, 3PM and PRA MAE.

**2022-23 (validation: decides), all who played** (41.6% of team-games scaled)

| variant | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling | 27,637 | **4.751** | 4.509 | 1.858 | 1.263 | 0.847 | 0.671 | 0.501 | 0.873 | 5.873 |
| 28+ fixed, others scaled DOWN only | 27,637 | 4.794 | **4.496** | **1.854** | **1.257** | **0.843** | **0.668** | **0.498** | **0.869** | **5.865** |

**2022-23 (validation: decides), projected 24+ (M6, unscaled)**

| variant | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling | 13,346 | **4.343** | 5.425 | **2.104** | 1.592 | 1.043 | 0.782 | 0.594 | 1.071 | **6.781** |
| 28+ fixed, others scaled DOWN only | 13,346 | 4.400 | **5.423** | 2.106 | **1.589** | **1.040** | **0.782** | **0.593** | **1.069** | 6.788 |

**2023-24 (test), all who played** (56.4% of team-games scaled)

| variant | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling | 28,098 | **4.624** | 4.443 | 1.831 | 1.312 | 0.848 | 0.664 | 0.524 | 0.856 | 5.843 |
| 28+ fixed, others scaled DOWN only | 28,098 | 4.675 | **4.416** | **1.823** | **1.303** | **0.843** | **0.660** | **0.519** | **0.851** | **5.812** |

**2023-24 (test), projected 24+ (M6, unscaled)**

| variant | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling | 13,954 | **4.334** | **5.393** | 2.086 | 1.630 | 1.053 | 0.782 | 0.637 | 1.065 | **6.825** |
| 28+ fixed, others scaled DOWN only | 13,954 | 4.429 | 5.403 | **2.084** | **1.627** | **1.052** | **0.782** | **0.635** | **1.063** | 6.843 |

**2024-25 (test), all who played** (57.5% of team-games scaled)

| variant | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling | 28,154 | **4.552** | 4.496 | 1.862 | 1.309 | 0.883 | 0.701 | 0.512 | 0.870 | 5.859 |
| 28+ fixed, others scaled DOWN only | 28,154 | 4.627 | **4.477** | **1.852** | **1.301** | **0.878** | **0.699** | **0.507** | **0.865** | **5.842** |

**2024-25 (test), projected 24+ (M6, unscaled)**

| variant | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling | 14,012 | **4.238** | **5.423** | 2.086 | 1.627 | 1.088 | 0.813 | 0.603 | 1.069 | **6.745** |
| 28+ fixed, others scaled DOWN only | 14,012 | 4.333 | 5.428 | **2.085** | **1.625** | **1.087** | **0.813** | **0.601** | **1.066** | 6.762 |

**2025-26 (test), all who played** (54.5% of team-games scaled)

| variant | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling | 28,610 | **4.537** | 4.450 | 1.838 | 1.314 | 0.875 | 0.709 | 0.503 | 0.880 | 5.801 |
| 28+ fixed, others scaled DOWN only | 28,610 | 4.611 | **4.435** | **1.831** | **1.307** | **0.870** | **0.707** | **0.498** | **0.875** | **5.795** |

**2025-26 (test), projected 24+ (M6, unscaled)**

| variant | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling | 13,916 | **4.214** | **5.352** | **2.058** | 1.633 | 1.073 | 0.821 | 0.598 | 1.067 | **6.693** |
| 28+ fixed, others scaled DOWN only | 13,916 | 4.316 | 5.370 | 2.059 | **1.631** | **1.072** | **0.820** | **0.595** | **1.065** | 6.733 |

**Decision: keep BENCH_SCALE_DOWN on with M6 minutes** (2022-23: PTS 4.509 -> 4.496, REB 1.858 -> 1.854, AST 1.263 -> 1.257, 3PM 0.847 -> 0.843, PRA 5.873 -> 5.865).
