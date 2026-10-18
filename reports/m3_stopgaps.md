# Opening-night stopgaps: appearance-share P(play) and 240-minute team scaling

Active = players listed in the box (like a perfect injury report); roster = active + players listed for the team before and after that game but not in it (like no injury report). Brier = mean (P(play) − appeared)². EV = MAE of P(play) × conditional projection vs actual (0 when he did not appear). Conditional MAE = players who played ≥ 1 min. Bold = best. DQ-flagged team-games excluded.

No-history prior, active games (fitted on 2022-23): lottery 0.83, first 0.63, second 0.51, undrafted 0.45, unknown 0.59

**Decision:** P(play) for players not on the report = share of his last 10 active games (82-game carryover). On active players (= not on the report, which is who it applies to live) it beats P(play) = 1.0 and the team-games share on Brier and EV MAE in every season, incl. the first 5 games. Only if the report missed injured players (roster population) would the team-games share be better. Team minutes scaling to 240 is NOT used: it makes minutes MAE worse in every season and setup, also in the teams' first 5 games. 28+ min fixed, others scaled to 240 (up capped at the rolling 82-game high): worse minutes on 2025-26 and in the first 5 games (scaling UP is what hurts) - not used. Down-only (teams over 240): better PTS/REB/AST/3PM/PRA in every season and in the first 5 games, minutes +0.03 worse in-season: off (projector.BENCH_SCALE_DOWN) pending the user's call.

## 2022-23 (tuning)

### 1. P(play) for players not on the report

**active, all games** (appearance rate 0.812)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 34,033 | 0.188 | 6.154 | 4.595 | 1.928 | 1.218 | 6.336 |
| share of team's last 10 games | 34,033 | 0.134 | 6.338 | 4.440 | 1.809 | 1.167 | 6.192 |
| share of his last 10 active games (chosen) | 34,033 | **0.108** | **5.594** | **4.273** | **1.778** | **1.146** | **5.842** |

**active, team's first 5 games (carryover)** (appearance rate 0.802)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 2,056 | 0.198 | 6.271 | 4.563 | 1.964 | 1.185 | 6.362 |
| share of team's last 10 games | 2,056 | 0.139 | 6.572 | 4.274 | 1.811 | **1.088** | 6.039 |
| share of his last 10 active games (chosen) | 2,056 | **0.115** | **5.649** | **4.144** | **1.790** | 1.098 | **5.720** |

**roster, all games** (appearance rate 0.678)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 40,776 | 0.322 | 7.816 | 5.123 | 2.092 | 1.305 | 7.346 |
| share of team's last 10 games | 40,776 | **0.152** | **6.580** | **4.354** | **1.743** | **1.120** | **6.196** |
| share of his last 10 active games (chosen) | 40,776 | 0.186 | 6.942 | 4.679 | 1.895 | 1.207 | 6.649 |

**roster, team's first 5 games (carryover)** (appearance rate 0.753)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 2,188 | 0.247 | 6.767 | 4.700 | 2.002 | 1.212 | 6.645 |
| share of team's last 10 games | 2,188 | 0.149 | 6.710 | 4.269 | **1.797** | **1.084** | 6.085 |
| share of his last 10 active games (chosen) | 2,188 | **0.138** | **6.001** | **4.223** | 1.805 | 1.113 | **5.908** |

### 2. Team minutes scaled to 240

**2022-23, all who played** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 27,637 | **5.069** | 4.633 | 1.909 | 1.288 | 0.863 | 0.677 | 0.506 | 0.887 | 6.099 |
| scaled, P(play)=1.0, active | 27,637 | 5.564 | 4.631 | **1.885** | **1.273** | **0.850** | 0.668 | 0.495 | **0.875** | 6.149 |
| scaled, active-games share, active | 27,637 | 5.138 | 4.588 | 1.899 | 1.275 | 0.861 | 0.676 | 0.506 | 0.882 | 6.025 |
| scaled, active-games share, roster | 27,637 | 5.896 | 4.729 | 1.906 | 1.287 | 0.852 | 0.667 | 0.491 | 0.883 | 6.331 |
| scaled, team-games share, roster | 27,637 | 5.148 | 4.650 | 1.918 | 1.291 | 0.866 | 0.679 | 0.507 | 0.889 | 6.130 |
| 28+ fixed, others to 240 (cap: high), active | 27,637 | 5.088 | **4.578** | 1.905 | 1.275 | 0.860 | 0.675 | 0.506 | 0.882 | **6.019** |
| 28+ fixed, others to 240 (cap: high), roster | 27,637 | 6.050 | 4.713 | 1.962 | 1.289 | 0.855 | **0.662** | **0.489** | 0.884 | 6.370 |
| 28+ fixed, others scaled DOWN only, active | 27,637 | 5.102 | 4.578 | 1.892 | 1.273 | 0.854 | 0.670 | 0.499 | 0.879 | 6.031 |

**2022-23, projected 24+ min (unscaled)** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 13,595 | **4.496** | 5.447 | **2.106** | 1.586 | 1.048 | 0.783 | 0.594 | 1.066 | **6.831** |
| scaled, P(play)=1.0, active | 13,595 | 5.647 | 5.590 | 2.114 | 1.587 | **1.039** | 0.778 | 0.582 | **1.058** | 7.163 |
| scaled, active-games share, active | 13,595 | 4.912 | 5.450 | 2.119 | **1.576** | 1.048 | 0.784 | 0.594 | 1.062 | 6.854 |
| scaled, active-games share, roster | 13,595 | 5.937 | 5.704 | 2.117 | 1.601 | 1.040 | **0.777** | **0.578** | 1.066 | 7.346 |
| scaled, team-games share, roster | 13,595 | 4.634 | 5.471 | 2.115 | 1.589 | 1.052 | 0.785 | 0.595 | 1.067 | 6.867 |
| 28+ fixed, others to 240 (cap: high), active | 13,595 | 4.668 | 5.441 | 2.120 | 1.582 | 1.048 | 0.784 | 0.594 | 1.066 | 6.841 |
| 28+ fixed, others to 240 (cap: high), roster | 13,595 | 5.314 | 5.560 | 2.163 | 1.597 | 1.049 | 0.783 | 0.587 | 1.071 | 7.114 |
| 28+ fixed, others scaled DOWN only, active | 13,595 | 4.602 | **5.438** | 2.107 | 1.579 | 1.045 | 0.782 | 0.592 | 1.064 | 6.837 |

**2022-23, team's first 5 games, all who played** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 1,648 | 5.114 | 4.602 | 1.944 | 1.258 | 0.840 | 0.657 | 0.533 | 0.876 | 6.119 |
| scaled, P(play)=1.0, active | 1,648 | 5.760 | 4.602 | 1.923 | **1.231** | **0.822** | **0.646** | **0.520** | 0.867 | 6.172 |
| scaled, active-games share, active | 1,648 | 5.229 | 4.583 | 1.948 | 1.246 | 0.837 | 0.656 | 0.531 | 0.872 | 6.105 |
| scaled, active-games share, roster | 1,648 | 5.349 | 4.579 | 1.928 | 1.245 | 0.831 | 0.652 | 0.526 | 0.871 | 6.095 |
| scaled, team-games share, roster | 1,648 | 5.883 | 4.881 | 2.064 | 1.332 | 0.876 | 0.672 | 0.544 | 0.895 | 6.602 |
| 28+ fixed, others to 240 (cap: high), active | 1,648 | 5.096 | 4.540 | 1.939 | 1.251 | 0.835 | 0.655 | 0.531 | 0.873 | 6.014 |
| 28+ fixed, others to 240 (cap: high), roster | 1,648 | 5.175 | 4.530 | 1.913 | 1.243 | 0.826 | 0.648 | 0.525 | 0.869 | 6.003 |
| 28+ fixed, others scaled DOWN only, active | 1,648 | **5.042** | **4.496** | **1.907** | 1.233 | 0.827 | 0.649 | 0.527 | **0.866** | **5.947** |

**2022-23, team's first 5 games, projected 24+ min (unscaled)** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 731 | **4.229** | 5.388 | 2.088 | 1.574 | 1.029 | 0.746 | 0.635 | 1.053 | 6.632 |
| scaled, P(play)=1.0, active | 731 | 5.963 | 5.638 | 2.139 | 1.574 | **1.020** | 0.744 | **0.622** | 1.056 | 7.168 |
| scaled, active-games share, active | 731 | 4.717 | 5.439 | 2.124 | 1.567 | 1.030 | 0.749 | 0.633 | **1.050** | 6.782 |
| scaled, active-games share, roster | 731 | 4.929 | 5.423 | 2.107 | 1.567 | 1.023 | 0.743 | 0.625 | 1.050 | 6.775 |
| scaled, team-games share, roster | 731 | 5.364 | 5.718 | 2.247 | 1.674 | 1.073 | 0.760 | 0.644 | 1.070 | 7.237 |
| 28+ fixed, others to 240 (cap: high), active | 731 | 4.277 | 5.352 | 2.109 | 1.578 | 1.025 | 0.745 | 0.633 | 1.055 | 6.592 |
| 28+ fixed, others to 240 (cap: high), roster | 731 | 4.441 | 5.356 | 2.099 | 1.574 | 1.021 | **0.743** | 0.630 | 1.053 | 6.625 |
| 28+ fixed, others scaled DOWN only, active | 731 | 4.291 | **5.326** | **2.078** | **1.564** | 1.022 | 0.743 | 0.632 | 1.050 | **6.559** |

Team scale factor (10th / 50th / 90th pct): scaled, P(play)=1.0, active: 0.797 / 0.892 / 1.028; scaled, active-games share, active: 0.887 / 0.978 / 1.151; scaled, active-games share, roster: 0.777 / 0.871 / 0.965; scaled, team-games share, roster: 0.951 / 0.997 / 1.078

## 2023-24 (test)

### 1. P(play) for players not on the report

**active, all games** (appearance rate 0.803)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 35,004 | 0.197 | 6.028 | 4.490 | 1.871 | 1.253 | 6.237 |
| share of team's last 10 games | 35,004 | 0.135 | 5.971 | 4.242 | 1.747 | 1.183 | 5.944 |
| share of his last 10 active games (chosen) | 35,004 | **0.113** | **5.446** | **4.153** | **1.727** | **1.176** | **5.732** |

**active, team's first 5 games (carryover)** (appearance rate 0.783)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 2,095 | 0.217 | 6.413 | 4.563 | 1.926 | 1.242 | 6.477 |
| share of team's last 10 games | 2,095 | 0.134 | 6.044 | **4.060** | **1.716** | **1.124** | 5.771 |
| share of his last 10 active games (chosen) | 2,095 | **0.119** | **5.533** | 4.067 | 1.723 | 1.142 | **5.718** |

**roster, all games** (appearance rate 0.651)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 43,169 | 0.349 | 7.524 | 4.863 | 1.986 | 1.297 | 7.030 |
| share of team's last 10 games | 43,169 | **0.145** | **5.946** | **3.980** | **1.615** | **1.082** | **5.681** |
| share of his last 10 active games (chosen) | 43,169 | 0.183 | 6.503 | 4.355 | 1.772 | 1.183 | 6.237 |

**roster, team's first 5 games (carryover)** (appearance rate 0.734)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 2,233 | 0.266 | 7.047 | 4.793 | 1.973 | 1.280 | 6.871 |
| share of team's last 10 games | 2,233 | 0.148 | 6.340 | **4.149** | **1.718** | **1.132** | **5.940** |
| share of his last 10 active games (chosen) | 2,233 | **0.147** | **6.062** | 4.259 | 1.756 | 1.171 | 6.048 |

### 2. Team minutes scaled to 240

**2023-24, all who played** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 28,098 | **4.925** | 4.517 | 1.860 | 1.322 | 0.857 | 0.667 | 0.523 | 0.864 | 5.983 |
| scaled, P(play)=1.0, active | 28,098 | 5.397 | 4.503 | 1.849 | 1.314 | **0.845** | 0.659 | 0.512 | **0.852** | 6.031 |
| scaled, active-games share, active | 28,098 | 4.955 | 4.490 | 1.859 | 1.316 | 0.855 | 0.667 | 0.523 | 0.861 | 5.940 |
| scaled, active-games share, roster | 28,098 | 5.687 | 4.588 | 1.868 | 1.329 | 0.848 | 0.659 | 0.510 | 0.855 | 6.202 |
| scaled, team-games share, roster | 28,098 | 4.981 | 4.543 | 1.865 | 1.327 | 0.859 | 0.668 | 0.524 | 0.865 | 6.030 |
| 28+ fixed, others to 240 (cap: high), active | 28,098 | 4.945 | 4.499 | 1.859 | 1.316 | 0.855 | 0.665 | 0.523 | 0.864 | 5.963 |
| 28+ fixed, others to 240 (cap: high), roster | 28,098 | 5.875 | 4.593 | 1.919 | 1.323 | 0.851 | **0.654** | **0.507** | 0.857 | 6.254 |
| 28+ fixed, others scaled DOWN only, active | 28,098 | 4.954 | **4.476** | **1.845** | **1.309** | 0.850 | 0.661 | 0.517 | 0.857 | **5.934** |

**2023-24, projected 24+ min (unscaled)** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 13,497 | **4.508** | 5.439 | **2.099** | 1.639 | 1.063 | 0.784 | 0.637 | 1.075 | **6.909** |
| scaled, P(play)=1.0, active | 13,497 | 5.551 | 5.526 | 2.118 | 1.651 | **1.054** | **0.779** | 0.625 | **1.063** | 7.170 |
| scaled, active-games share, active | 13,497 | 4.784 | **5.437** | 2.122 | 1.640 | 1.062 | 0.785 | 0.636 | 1.071 | 6.928 |
| scaled, active-games share, roster | 13,497 | 5.900 | 5.662 | 2.135 | 1.673 | 1.060 | 0.779 | **0.623** | 1.068 | 7.426 |
| scaled, team-games share, roster | 13,497 | 4.624 | 5.484 | 2.109 | 1.648 | 1.067 | 0.785 | 0.638 | 1.075 | 6.991 |
| 28+ fixed, others to 240 (cap: high), active | 13,497 | 4.635 | 5.450 | 2.113 | 1.640 | 1.062 | 0.783 | 0.636 | 1.074 | 6.944 |
| 28+ fixed, others to 240 (cap: high), roster | 13,497 | 5.341 | 5.583 | 2.164 | 1.652 | 1.068 | 0.783 | 0.631 | 1.076 | 7.238 |
| 28+ fixed, others scaled DOWN only, active | 13,497 | 4.603 | 5.444 | 2.101 | **1.636** | 1.061 | 0.782 | 0.634 | 1.072 | 6.935 |

**2023-24, team's first 5 games, all who played** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 1,640 | **4.883** | 4.419 | 1.856 | 1.283 | 0.877 | 0.691 | 0.533 | 0.902 | 5.957 |
| scaled, P(play)=1.0, active | 1,640 | 5.701 | 4.380 | 1.874 | 1.277 | 0.863 | 0.685 | **0.519** | 0.903 | 6.049 |
| scaled, active-games share, active | 1,640 | 5.021 | 4.388 | 1.857 | 1.280 | 0.872 | 0.691 | 0.528 | **0.898** | 5.942 |
| scaled, active-games share, roster | 1,640 | 5.195 | 4.387 | 1.858 | 1.282 | 0.870 | 0.686 | 0.525 | 0.901 | 5.989 |
| scaled, team-games share, roster | 1,640 | 5.460 | 4.700 | 1.932 | 1.339 | 0.899 | 0.699 | 0.541 | 0.916 | 6.407 |
| 28+ fixed, others to 240 (cap: high), active | 1,640 | 5.015 | 4.389 | 1.865 | 1.267 | 0.870 | 0.690 | 0.530 | 0.904 | 5.953 |
| 28+ fixed, others to 240 (cap: high), roster | 1,640 | 5.184 | **4.328** | 1.868 | 1.268 | **0.861** | **0.685** | 0.526 | 0.899 | 5.956 |
| 28+ fixed, others scaled DOWN only, active | 1,640 | 4.964 | 4.332 | **1.850** | **1.263** | 0.866 | 0.687 | 0.527 | 0.898 | **5.884** |

**2023-24, team's first 5 games, projected 24+ min (unscaled)** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 758 | **4.166** | 5.108 | **2.119** | **1.592** | 1.079 | 0.805 | 0.634 | 1.131 | **6.784** |
| scaled, P(play)=1.0, active | 758 | 5.863 | 5.232 | 2.206 | 1.630 | 1.077 | 0.809 | **0.619** | 1.148 | 7.253 |
| scaled, active-games share, active | 758 | 4.598 | 5.118 | 2.146 | 1.611 | 1.076 | 0.809 | 0.627 | **1.127** | 6.868 |
| scaled, active-games share, roster | 758 | 4.886 | 5.175 | 2.153 | 1.620 | 1.083 | **0.803** | 0.624 | 1.140 | 7.012 |
| scaled, team-games share, roster | 758 | 5.137 | 5.530 | 2.221 | 1.684 | 1.108 | 0.812 | 0.640 | 1.142 | 7.452 |
| 28+ fixed, others to 240 (cap: high), active | 758 | 4.351 | 5.095 | 2.146 | 1.597 | 1.076 | 0.808 | 0.631 | 1.134 | 6.813 |
| 28+ fixed, others to 240 (cap: high), roster | 758 | 4.517 | 5.085 | 2.162 | 1.609 | **1.074** | 0.808 | 0.629 | 1.135 | 6.898 |
| 28+ fixed, others scaled DOWN only, active | 758 | 4.321 | **5.073** | 2.146 | 1.596 | 1.074 | 0.808 | 0.630 | 1.134 | 6.818 |

Team scale factor (10th / 50th / 90th pct): scaled, P(play)=1.0, active: 0.807 / 0.895 / 1.012; scaled, active-games share, active: 0.9 / 0.982 / 1.132; scaled, active-games share, roster: 0.785 / 0.876 / 0.964; scaled, team-games share, roster: 0.952 / 0.996 / 1.071

## 2024-25 (test)

### 1. P(play) for players not on the report

**active, all games** (appearance rate 0.800)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 35,198 | 0.200 | 6.341 | 4.674 | 1.956 | 1.286 | 6.508 |
| share of team's last 10 games | 35,198 | 0.143 | 6.337 | 4.419 | 1.818 | 1.205 | 6.222 |
| share of his last 10 active games (chosen) | 35,198 | **0.119** | **5.735** | **4.314** | **1.792** | **1.196** | **5.957** |

**active, team's first 5 games (carryover)** (appearance rate 0.810)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 2,071 | 0.190 | 5.779 | 4.538 | 1.850 | 1.207 | 6.074 |
| share of team's last 10 games | 2,071 | 0.136 | 5.828 | 4.131 | 1.688 | **1.097** | 5.625 |
| share of his last 10 active games (chosen) | 2,071 | **0.106** | **5.125** | **4.116** | **1.674** | 1.110 | **5.426** |

**roster, all games** (appearance rate 0.655)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 43,009 | 0.345 | 8.031 | 5.170 | 2.136 | 1.362 | 7.515 |
| share of team's last 10 games | 43,009 | **0.156** | **6.422** | **4.221** | **1.717** | **1.129** | **6.068** |
| share of his last 10 active games (chosen) | 43,009 | 0.192 | 6.941 | 4.616 | 1.888 | 1.230 | 6.634 |

**roster, team's first 5 games (carryover)** (appearance rate 0.752)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 2,229 | 0.248 | 6.362 | 4.676 | 1.891 | 1.233 | 6.386 |
| share of team's last 10 games | 2,229 | 0.146 | 5.988 | **4.111** | **1.663** | **1.086** | 5.661 |
| share of his last 10 active games (chosen) | 2,229 | **0.133** | **5.552** | 4.195 | 1.688 | 1.124 | **5.636** |

### 2. Team minutes scaled to 240

**2024-25, all who played** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 28,154 | 4.929 | 4.591 | 1.894 | 1.324 | 0.893 | 0.704 | 0.514 | 0.878 | 6.049 |
| scaled, P(play)=1.0, active | 28,154 | 5.528 | 4.592 | 1.887 | 1.311 | **0.880** | 0.698 | 0.500 | **0.871** | 6.144 |
| scaled, active-games share, active | 28,154 | 4.958 | **4.540** | 1.886 | 1.315 | 0.889 | 0.704 | 0.514 | 0.875 | **5.964** |
| scaled, active-games share, roster | 28,154 | 5.784 | 4.686 | 1.910 | 1.330 | 0.885 | 0.700 | 0.499 | 0.876 | 6.323 |
| scaled, team-games share, roster | 28,154 | 5.036 | 4.620 | 1.905 | 1.333 | 0.896 | 0.706 | 0.515 | 0.881 | 6.096 |
| 28+ fixed, others to 240 (cap: high), active | 28,154 | **4.908** | 4.552 | 1.887 | 1.314 | 0.890 | 0.703 | 0.514 | 0.876 | 5.981 |
| 28+ fixed, others to 240 (cap: high), roster | 28,154 | 5.959 | 4.687 | 1.951 | 1.330 | 0.887 | **0.696** | **0.497** | 0.876 | 6.352 |
| 28+ fixed, others scaled DOWN only, active | 28,154 | 4.941 | 4.544 | **1.879** | **1.310** | 0.885 | 0.700 | 0.508 | 0.872 | 5.988 |

**2024-25, projected 24+ min (unscaled)** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 13,521 | **4.412** | 5.463 | 2.092 | 1.624 | 1.097 | 0.813 | 0.604 | 1.071 | 6.826 |
| scaled, P(play)=1.0, active | 13,521 | 5.690 | 5.591 | 2.120 | 1.627 | **1.087** | **0.811** | 0.590 | 1.070 | 7.195 |
| scaled, active-games share, active | 13,521 | 4.728 | **5.434** | 2.102 | 1.619 | 1.094 | 0.814 | 0.604 | 1.069 | **6.800** |
| scaled, active-games share, roster | 13,521 | 5.843 | 5.697 | 2.132 | 1.654 | 1.092 | 0.814 | **0.588** | 1.076 | 7.389 |
| scaled, team-games share, roster | 13,521 | 4.559 | 5.498 | 2.103 | 1.638 | 1.100 | 0.815 | 0.605 | 1.073 | 6.884 |
| 28+ fixed, others to 240 (cap: high), active | 13,521 | 4.531 | 5.467 | 2.105 | 1.622 | 1.097 | 0.814 | 0.604 | 1.071 | 6.841 |
| 28+ fixed, others to 240 (cap: high), roster | 13,521 | 5.253 | 5.589 | 2.143 | 1.643 | 1.101 | 0.816 | 0.598 | 1.077 | 7.138 |
| 28+ fixed, others scaled DOWN only, active | 13,521 | 4.484 | 5.457 | **2.091** | **1.619** | 1.094 | 0.812 | 0.602 | **1.068** | 6.829 |

**2024-25, team's first 5 games, all who played** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 1,677 | 4.650 | 4.574 | 1.835 | 1.262 | 0.889 | 0.682 | 0.528 | 0.859 | 5.792 |
| scaled, P(play)=1.0, active | 1,677 | 5.296 | 4.556 | 1.848 | **1.226** | **0.881** | 0.677 | **0.517** | 0.861 | 5.891 |
| scaled, active-games share, active | 1,677 | 4.808 | 4.565 | 1.856 | 1.256 | 0.889 | 0.681 | 0.528 | 0.859 | 5.829 |
| scaled, active-games share, roster | 1,677 | 4.972 | 4.559 | 1.840 | 1.246 | 0.886 | 0.679 | 0.523 | 0.861 | 5.822 |
| scaled, team-games share, roster | 1,677 | 5.632 | 4.919 | 1.950 | 1.352 | 0.922 | 0.694 | 0.543 | 0.889 | 6.367 |
| 28+ fixed, others to 240 (cap: high), active | 1,677 | 4.793 | 4.577 | 1.857 | 1.254 | 0.890 | 0.678 | 0.526 | 0.860 | 5.845 |
| 28+ fixed, others to 240 (cap: high), roster | 1,677 | 4.897 | 4.534 | 1.820 | 1.248 | 0.886 | **0.675** | 0.521 | 0.859 | 5.796 |
| 28+ fixed, others scaled DOWN only, active | 1,677 | **4.629** | **4.509** | **1.815** | 1.245 | 0.883 | 0.675 | 0.522 | **0.856** | **5.730** |

**2024-25, team's first 5 games, projected 24+ min (unscaled)** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 758 | **4.182** | 5.663 | 2.132 | 1.578 | **1.149** | 0.780 | 0.628 | 1.062 | **6.855** |
| scaled, P(play)=1.0, active | 758 | 5.690 | 5.813 | 2.208 | **1.560** | 1.151 | 0.782 | **0.618** | 1.077 | 7.319 |
| scaled, active-games share, active | 758 | 4.648 | 5.678 | 2.176 | 1.584 | 1.151 | 0.779 | 0.628 | 1.063 | 6.986 |
| scaled, active-games share, roster | 758 | 4.971 | 5.724 | 2.178 | 1.574 | 1.151 | 0.779 | 0.626 | 1.067 | 7.039 |
| scaled, team-games share, roster | 758 | 5.524 | 6.045 | 2.245 | 1.712 | 1.187 | 0.791 | 0.642 | 1.090 | 7.502 |
| 28+ fixed, others to 240 (cap: high), active | 758 | 4.345 | 5.669 | 2.158 | 1.588 | 1.153 | **0.775** | 0.627 | 1.064 | 6.935 |
| 28+ fixed, others to 240 (cap: high), roster | 758 | 4.533 | 5.676 | 2.141 | 1.595 | 1.153 | 0.777 | 0.627 | **1.061** | 6.951 |
| 28+ fixed, others scaled DOWN only, active | 758 | 4.271 | **5.647** | **2.127** | 1.581 | 1.151 | 0.776 | 0.626 | 1.063 | 6.888 |

Team scale factor (10th / 50th / 90th pct): scaled, P(play)=1.0, active: 0.773 / 0.885 / 1.007; scaled, active-games share, active: 0.894 / 0.988 / 1.133; scaled, active-games share, roster: 0.773 / 0.872 / 0.977; scaled, team-games share, roster: 0.948 / 0.998 / 1.078

## 2025-26 (test · decision season)

### 1. P(play) for players not on the report

**active, all games** (appearance rate 0.819)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 34,933 | 0.181 | 6.274 | 4.697 | 1.945 | 1.317 | 6.522 |
| share of team's last 10 games | 34,933 | 0.141 | 6.455 | 4.521 | 1.827 | 1.241 | 6.360 |
| share of his last 10 active games (chosen) | 34,933 | **0.113** | **5.768** | **4.360** | **1.795** | **1.230** | **6.018** |

**active, team's first 5 games (carryover)** (appearance rate 0.827)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 2,017 | 0.173 | 6.200 | 4.676 | 1.916 | 1.312 | 6.496 |
| share of team's last 10 games | 2,017 | 0.145 | 6.656 | 4.462 | 1.776 | **1.215** | 6.277 |
| share of his last 10 active games (chosen) | 2,017 | **0.113** | **5.832** | **4.330** | **1.743** | 1.227 | **5.969** |

**roster, all games** (appearance rate 0.676)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 42,348 | 0.324 | 8.114 | 5.321 | 2.155 | 1.402 | 7.693 |
| share of team's last 10 games | 42,348 | **0.156** | **6.591** | **4.367** | **1.745** | **1.164** | **6.263** |
| share of his last 10 active games (chosen) | 42,348 | 0.193 | 7.133 | 4.790 | 1.928 | 1.273 | 6.863 |

**roster, team's first 5 games (carryover)** (appearance rate 0.764)

| P(play) | n | Brier | EV MIN | EV PTS | EV REB | EV AST | EV PRA |
|---|---|---|---|---|---|---|---|
| P(play) = 1.0 (current) | 2,184 | 0.236 | 6.966 | 4.894 | 2.003 | 1.335 | 6.931 |
| share of team's last 10 games | 2,184 | 0.158 | 6.881 | 4.468 | **1.772** | **1.199** | 6.353 |
| share of his last 10 active games (chosen) | 2,184 | **0.145** | **6.375** | **4.467** | 1.790 | 1.234 | **6.263** |

### 2. Team minutes scaled to 240

**2025-26, all who played** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 28,610 | **4.927** | 4.554 | 1.874 | 1.332 | 0.887 | 0.713 | 0.507 | 0.891 | 6.006 |
| scaled, P(play)=1.0, active | 28,610 | 5.440 | 4.567 | 1.861 | 1.322 | **0.874** | 0.705 | 0.494 | **0.883** | 6.109 |
| scaled, active-games share, active | 28,610 | 4.966 | 4.515 | 1.871 | 1.326 | 0.885 | 0.712 | 0.506 | 0.887 | 5.958 |
| scaled, active-games share, roster | 28,610 | 5.745 | 4.654 | 1.877 | 1.337 | 0.875 | **0.705** | 0.492 | 0.886 | 6.273 |
| scaled, team-games share, roster | 28,610 | 5.000 | 4.579 | 1.887 | 1.338 | 0.891 | 0.715 | 0.508 | 0.892 | 6.052 |
| 28+ fixed, others to 240 (cap: high), active | 28,610 | 4.952 | 4.522 | 1.872 | 1.326 | 0.885 | 0.712 | 0.506 | 0.886 | 5.963 |
| 28+ fixed, others to 240 (cap: high), roster | 28,610 | 5.967 | 4.656 | 1.926 | 1.337 | 0.879 | 0.705 | **0.490** | 0.885 | 6.317 |
| 28+ fixed, others scaled DOWN only, active | 28,610 | 4.955 | **4.510** | **1.859** | **1.319** | 0.879 | 0.709 | 0.501 | 0.883 | **5.952** |

**2025-26, projected 24+ min (unscaled)** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 13,269 | **4.415** | 5.403 | 2.068 | 1.637 | 1.079 | 0.822 | 0.601 | 1.073 | **6.781** |
| scaled, P(play)=1.0, active | 13,269 | 5.492 | 5.534 | 2.076 | 1.647 | **1.069** | 0.817 | 0.588 | 1.072 | 7.135 |
| scaled, active-games share, active | 13,269 | 4.732 | 5.396 | 2.084 | 1.638 | 1.081 | 0.823 | 0.600 | 1.070 | 6.816 |
| scaled, active-games share, roster | 13,269 | 5.793 | 5.660 | 2.083 | 1.669 | 1.070 | **0.815** | **0.586** | 1.075 | 7.349 |
| scaled, team-games share, roster | 13,269 | 4.539 | 5.441 | 2.084 | 1.645 | 1.084 | 0.824 | 0.602 | 1.074 | 6.852 |
| 28+ fixed, others to 240 (cap: high), active | 13,269 | 4.598 | 5.417 | 2.079 | 1.641 | 1.081 | 0.824 | 0.601 | 1.072 | 6.825 |
| 28+ fixed, others to 240 (cap: high), roster | 13,269 | 5.333 | 5.550 | 2.116 | 1.655 | 1.081 | 0.825 | 0.594 | 1.076 | 7.133 |
| 28+ fixed, others scaled DOWN only, active | 13,269 | 4.508 | **5.393** | **2.065** | **1.634** | 1.076 | 0.822 | 0.598 | **1.070** | 6.787 |

**2025-26, team's first 5 games, all who played** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 1,669 | 5.074 | 4.662 | 1.880 | 1.361 | 0.877 | 0.688 | 0.495 | 0.895 | 6.201 |
| scaled, P(play)=1.0, active | 1,669 | 5.573 | 4.678 | **1.835** | **1.346** | **0.860** | **0.685** | **0.480** | 0.893 | 6.264 |
| scaled, active-games share, active | 1,669 | 5.125 | 4.659 | 1.881 | 1.365 | 0.881 | 0.694 | 0.499 | 0.892 | 6.235 |
| scaled, active-games share, roster | 1,669 | 5.178 | 4.628 | 1.859 | 1.355 | 0.873 | 0.687 | 0.491 | 0.896 | 6.169 |
| scaled, team-games share, roster | 1,669 | 5.900 | 4.954 | 2.012 | 1.425 | 0.918 | 0.706 | 0.518 | 0.915 | 6.721 |
| 28+ fixed, others to 240 (cap: high), active | 1,669 | 5.179 | 4.667 | 1.888 | 1.363 | 0.881 | 0.695 | 0.499 | 0.892 | 6.236 |
| 28+ fixed, others to 240 (cap: high), roster | 1,669 | 5.198 | 4.610 | 1.862 | 1.348 | 0.870 | 0.688 | 0.489 | 0.892 | 6.132 |
| 28+ fixed, others scaled DOWN only, active | 1,669 | **5.033** | **4.594** | 1.857 | 1.349 | 0.869 | 0.688 | 0.489 | **0.890** | **6.103** |

**2025-26, team's first 5 games, projected 24+ min (unscaled)** (conditional MAE)

| projection | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |
|---|---|---|---|---|---|---|---|---|---|---|
| no scaling (current) | 718 | **4.206** | 5.661 | 2.082 | 1.735 | 1.110 | 0.802 | 0.591 | 1.072 | 7.034 |
| scaled, P(play)=1.0, active | 718 | 5.485 | 5.944 | **2.053** | 1.743 | **1.104** | **0.801** | **0.577** | 1.079 | 7.516 |
| scaled, active-games share, active | 718 | 4.566 | 5.690 | 2.103 | 1.747 | 1.122 | 0.813 | 0.597 | 1.072 | 7.184 |
| scaled, active-games share, roster | 718 | 4.663 | 5.711 | 2.071 | 1.739 | 1.120 | 0.804 | 0.588 | 1.081 | 7.155 |
| scaled, team-games share, roster | 718 | 5.531 | 6.003 | 2.246 | 1.815 | 1.169 | 0.829 | 0.620 | 1.099 | 7.692 |
| 28+ fixed, others to 240 (cap: high), active | 718 | 4.419 | 5.689 | 2.092 | 1.733 | 1.115 | 0.811 | 0.594 | 1.070 | 7.115 |
| 28+ fixed, others to 240 (cap: high), roster | 718 | 4.500 | 5.727 | 2.078 | 1.728 | 1.121 | 0.809 | 0.589 | 1.075 | 7.119 |
| 28+ fixed, others scaled DOWN only, active | 718 | 4.229 | **5.636** | 2.068 | **1.725** | 1.110 | 0.804 | 0.587 | **1.070** | **6.984** |

Team scale factor (10th / 50th / 90th pct): scaled, P(play)=1.0, active: 0.789 / 0.892 / 1.012; scaled, active-games share, active: 0.897 / 0.989 / 1.137; scaled, active-games share, roster: 0.762 / 0.865 / 0.971; scaled, team-games share, roster: 0.951 / 1.001 / 1.082
