# Minutes challengers: season-start carryover, role reset, bench scale-down

    python -m scripts.backtest_minutes_role        -> reports/m3_minutes_role.md

Why: early-season role changes (e.g. Ty Jerome 2026-27: 32 min in 3 straight starts, projected 22.6) lag because the carried-over average still counts like ~3.4 games, and BENCH_SCALE_DOWN then squeezes players just under 28 min when a team's Σ P(play)·minutes is inflated by fringe players.  Live baseline = structural minutes + BENCH_SCALE_DOWN (28+ fixed, others scaled down, teams over 240), P(play) for players not on the report = active-games appearance share. Population: box-listed (active) players, DQ team-games excluded. Scored on conditional MAE (played >= 1 min): all games and the team's first 15 games (where the carryover matters). Variants are chosen on 2022-23 (tuning); 2023-24, 2024-25, 2025-26 are one-shot tests, each reported separately. Promotion check (spec 8.4 adapted to MAE, no distributions yet): game-clustered bootstrap p < 0.05 on PRA and MIN over the three test seasons together, and no stat worse by > 1% in any test season. Live code is unchanged (defaults = None).

Chosen on 2022-23: **carry weight 1 + factor floor 0.85** (best structural variant + best scale variant, average relative MAE change over MIN/PTS/REB/AST/3PM/PRA, all games and first 15 games equally weighted).

## 2022-23 (tuning), all games (conditional MAE)

| variant | n | MIN | PTS | REB | AST | 3PM | PRA | avg Δ vs current |
|---|---|---|---|---|---|---|---|---|
| minutes: current | 27,637 | 5.102 | 4.578 | 1.892 | 1.273 | 0.854 | 6.031 | +0.00% |
| minutes: carry weight 2 | 27,637 | 5.098 | **4.578** | 1.891 | 1.273 | 0.854 | 6.030 | -0.02% |
| minutes: carry weight 1 | 27,637 | 5.098 | 4.579 | 1.891 | 1.273 | **0.854** | 6.030 | -0.02% |
| minutes: role reset 6 min | 27,637 | 5.107 | 4.579 | 1.891 | **1.273** | 0.854 | 6.034 | +0.03% |
| minutes: role reset 4 min | 27,637 | 5.111 | 4.580 | 1.892 | 1.273 | 0.854 | 6.036 | +0.05% |
| scale: 24+ fixed | 27,637 | 5.127 | 4.583 | 1.895 | 1.275 | 0.854 | 6.041 | +0.18% |
| scale: fringe P(play)<0.6 not counted | 27,637 | 5.077 | 4.597 | 1.897 | 1.278 | 0.857 | 6.053 | +0.22% |
| scale: factor floor 0.85 | 27,637 | 5.040 | 4.583 | 1.890 | 1.276 | 0.856 | 6.026 | -0.14% |
| combo: carry weight 1 + factor floor 0.85 | 27,637 | **5.036** | 4.583 | **1.888** | 1.276 | 0.856 | **6.025** | -0.18% |

## 2022-23 (tuning), team first 15 games (conditional MAE)

| variant | n | MIN | PTS | REB | AST | 3PM | PRA | avg Δ vs current |
|---|---|---|---|---|---|---|---|---|
| minutes: current | 4,837 | 4.975 | **4.508** | 1.888 | 1.245 | 0.838 | 5.921 | +0.00% |
| minutes: carry weight 2 | 4,837 | 4.955 | 4.509 | 1.884 | 1.245 | 0.838 | **5.917** | -0.11% |
| minutes: carry weight 1 | 4,837 | 4.957 | 4.514 | 1.882 | 1.245 | **0.837** | 5.917 | -0.11% |
| minutes: role reset 6 min | 4,837 | 4.997 | 4.516 | 1.886 | 1.245 | 0.838 | 5.934 | +0.12% |
| minutes: role reset 4 min | 4,837 | 5.018 | 4.519 | 1.888 | **1.245** | 0.838 | 5.941 | +0.24% |
| scale: 24+ fixed | 4,837 | 5.019 | 4.529 | 1.891 | 1.247 | 0.839 | 5.959 | +0.41% |
| scale: fringe P(play)<0.6 not counted | 4,837 | 4.970 | 4.537 | 1.900 | 1.251 | 0.842 | 5.963 | +0.47% |
| scale: factor floor 0.85 | 4,837 | 4.959 | 4.518 | 1.888 | 1.248 | 0.839 | 5.932 | +0.10% |
| combo: carry weight 1 + factor floor 0.85 | 4,837 | **4.938** | 4.522 | **1.882** | 1.248 | 0.839 | 5.927 | -0.05% |

## 2023-24 (one-shot test), all games (conditional MAE)

| variant | n | MIN | PTS | REB | AST | 3PM | PRA | avg Δ vs current |
|---|---|---|---|---|---|---|---|---|
| minutes: current | 28,098 | 4.954 | 4.476 | 1.845 | 1.309 | 0.850 | 5.934 | +0.00% |
| minutes: carry weight 2 | 28,098 | 4.947 | 4.475 | 1.845 | 1.309 | 0.850 | 5.932 | -0.05% |
| minutes: carry weight 1 | 28,098 | 4.941 | 4.475 | **1.844** | **1.308** | 0.850 | 5.931 | -0.09% |
| minutes: role reset 6 min | 28,098 | 4.950 | 4.475 | 1.846 | 1.309 | 0.850 | 5.936 | -0.02% |
| minutes: role reset 4 min | 28,098 | 4.951 | 4.475 | 1.845 | 1.309 | 0.850 | 5.935 | -0.03% |
| scale: 24+ fixed | 28,098 | 4.969 | **4.471** | 1.847 | 1.309 | **0.850** | 5.931 | +0.03% |
| scale: fringe P(play)<0.6 not counted | 28,098 | 4.929 | 4.491 | 1.850 | 1.314 | 0.853 | 5.946 | +0.15% |
| scale: factor floor 0.85 | 28,098 | 4.906 | 4.480 | 1.846 | 1.311 | 0.851 | 5.933 | -0.10% |
| combo: carry weight 1 + factor floor 0.85 | 28,098 | **4.893** | 4.478 | 1.844 | 1.310 | 0.851 | **5.928** | -0.21% |

## 2023-24 (one-shot test), team first 15 games (conditional MAE)

| variant | n | MIN | PTS | REB | AST | 3PM | PRA | avg Δ vs current |
|---|---|---|---|---|---|---|---|---|
| minutes: current | 4,866 | 4.882 | 4.375 | 1.838 | 1.290 | 0.834 | 5.833 | +0.00% |
| minutes: carry weight 2 | 4,866 | 4.857 | 4.370 | 1.836 | 1.289 | 0.833 | 5.824 | -0.19% |
| minutes: carry weight 1 | 4,866 | 4.838 | **4.368** | 1.835 | 1.288 | **0.832** | 5.823 | -0.31% |
| minutes: role reset 6 min | 4,866 | 4.876 | 4.371 | 1.841 | 1.288 | 0.833 | 5.843 | -0.03% |
| minutes: role reset 4 min | 4,866 | 4.879 | 4.370 | 1.839 | 1.288 | 0.832 | 5.837 | -0.07% |
| scale: 24+ fixed | 4,866 | 4.895 | 4.372 | 1.840 | **1.286** | 0.834 | 5.823 | -0.04% |
| scale: fringe P(play)<0.6 not counted | 4,866 | 4.854 | 4.399 | 1.845 | 1.296 | 0.837 | 5.850 | +0.24% |
| scale: factor floor 0.85 | 4,866 | 4.843 | 4.378 | 1.838 | 1.291 | 0.834 | 5.831 | -0.10% |
| combo: carry weight 1 + factor floor 0.85 | 4,866 | **4.793** | 4.369 | **1.834** | 1.288 | 0.833 | **5.817** | -0.46% |

## 2024-25 (one-shot test), all games (conditional MAE)

| variant | n | MIN | PTS | REB | AST | 3PM | PRA | avg Δ vs current |
|---|---|---|---|---|---|---|---|---|
| minutes: current | 28,154 | 4.941 | 4.544 | 1.879 | 1.310 | 0.885 | 5.988 | +0.00% |
| minutes: carry weight 2 | 28,154 | 4.937 | 4.543 | **1.878** | 1.309 | 0.885 | 5.986 | -0.04% |
| minutes: carry weight 1 | 28,154 | 4.935 | **4.542** | 1.879 | **1.309** | 0.885 | **5.985** | -0.06% |
| minutes: role reset 6 min | 28,154 | 4.944 | 4.545 | 1.880 | 1.309 | 0.885 | 5.989 | +0.01% |
| minutes: role reset 4 min | 28,154 | 4.946 | 4.545 | 1.879 | 1.309 | **0.885** | 5.990 | +0.02% |
| scale: 24+ fixed | 28,154 | 4.977 | 4.548 | 1.884 | 1.311 | 0.885 | 6.003 | +0.24% |
| scale: fringe P(play)<0.6 not counted | 28,154 | 4.923 | 4.560 | 1.883 | 1.314 | 0.888 | 6.005 | +0.19% |
| scale: factor floor 0.85 | 28,154 | 4.901 | 4.551 | 1.879 | 1.312 | 0.888 | 5.992 | -0.01% |
| combo: carry weight 1 + factor floor 0.85 | 28,154 | **4.896** | 4.549 | 1.879 | 1.311 | 0.887 | 5.989 | -0.07% |

## 2024-25 (one-shot test), team first 15 games (conditional MAE)

| variant | n | MIN | PTS | REB | AST | 3PM | PRA | avg Δ vs current |
|---|---|---|---|---|---|---|---|---|
| minutes: current | 4,899 | 4.712 | 4.453 | 1.802 | 1.279 | 0.880 | 5.752 | +0.00% |
| minutes: carry weight 2 | 4,899 | 4.696 | 4.448 | **1.801** | 1.278 | 0.879 | 5.747 | -0.13% |
| minutes: carry weight 1 | 4,899 | 4.694 | **4.446** | 1.802 | **1.276** | **0.878** | 5.745 | -0.17% |
| minutes: role reset 6 min | 4,899 | 4.728 | 4.456 | 1.806 | 1.278 | 0.879 | 5.761 | +0.09% |
| minutes: role reset 4 min | 4,899 | 4.741 | 4.457 | 1.805 | 1.278 | 0.879 | 5.764 | +0.15% |
| scale: 24+ fixed | 4,899 | 4.736 | 4.462 | 1.812 | 1.279 | 0.881 | 5.772 | +0.29% |
| scale: fringe P(play)<0.6 not counted | 4,899 | 4.689 | 4.468 | 1.804 | 1.283 | 0.881 | 5.763 | +0.11% |
| scale: factor floor 0.85 | 4,899 | 4.666 | 4.458 | 1.802 | 1.281 | 0.881 | 5.752 | -0.09% |
| combo: carry weight 1 + factor floor 0.85 | 4,899 | **4.649** | 4.450 | 1.801 | 1.278 | 0.880 | **5.744** | -0.28% |

## 2025-26 (one-shot test), all games (conditional MAE)

| variant | n | MIN | PTS | REB | AST | 3PM | PRA | avg Δ vs current |
|---|---|---|---|---|---|---|---|---|
| minutes: current | 28,610 | 4.955 | 4.510 | 1.859 | 1.319 | 0.879 | 5.952 | +0.00% |
| minutes: carry weight 2 | 28,610 | 4.945 | 4.508 | 1.858 | 1.319 | 0.879 | 5.947 | -0.08% |
| minutes: carry weight 1 | 28,610 | 4.943 | **4.507** | **1.858** | **1.318** | **0.879** | **5.945** | -0.11% |
| minutes: role reset 6 min | 28,610 | 4.958 | 4.511 | 1.859 | 1.319 | 0.879 | 5.953 | +0.01% |
| minutes: role reset 4 min | 28,610 | 4.958 | 4.511 | 1.860 | 1.318 | 0.879 | 5.953 | +0.00% |
| scale: 24+ fixed | 28,610 | 4.974 | 4.514 | 1.862 | 1.320 | 0.879 | 5.959 | +0.13% |
| scale: fringe P(play)<0.6 not counted | 28,610 | 4.929 | 4.520 | 1.862 | 1.323 | 0.882 | 5.962 | +0.09% |
| scale: factor floor 0.85 | 28,610 | 4.918 | 4.515 | 1.860 | 1.321 | 0.881 | 5.953 | -0.05% |
| combo: carry weight 1 + factor floor 0.85 | 28,610 | **4.906** | 4.511 | 1.859 | 1.320 | 0.880 | 5.945 | -0.16% |

## 2025-26 (one-shot test), team first 15 games (conditional MAE)

| variant | n | MIN | PTS | REB | AST | 3PM | PRA | avg Δ vs current |
|---|---|---|---|---|---|---|---|---|
| minutes: current | 4,958 | 4.810 | 4.485 | 1.836 | 1.309 | 0.870 | 5.921 | +0.00% |
| minutes: carry weight 2 | 4,958 | 4.770 | 4.475 | 1.831 | 1.307 | 0.868 | 5.898 | -0.34% |
| minutes: carry weight 1 | 4,958 | 4.767 | 4.471 | **1.830** | **1.305** | **0.867** | 5.891 | -0.45% |
| minutes: role reset 6 min | 4,958 | 4.832 | 4.484 | 1.834 | 1.307 | 0.869 | 5.922 | +0.01% |
| minutes: role reset 4 min | 4,958 | 4.831 | 4.484 | 1.835 | 1.307 | 0.868 | 5.920 | -0.00% |
| scale: 24+ fixed | 4,958 | 4.833 | 4.482 | 1.839 | 1.311 | 0.869 | 5.924 | +0.11% |
| scale: fringe P(play)<0.6 not counted | 4,958 | 4.803 | 4.498 | 1.841 | 1.313 | 0.872 | 5.942 | +0.22% |
| scale: factor floor 0.85 | 4,958 | 4.790 | 4.486 | 1.837 | 1.309 | 0.870 | 5.919 | -0.05% |
| combo: carry weight 1 + factor floor 0.85 | 4,958 | **4.748** | **4.471** | 1.831 | 1.305 | 0.868 | **5.887** | -0.50% |

## Promotion check (test seasons)

Game-clustered bootstrap p (challenger not better), 3 test seasons together: MIN 0.000, PRA 0.044. Worst single-stat change in any test season (all games): +0.20%.

| season | MIN | PTS | REB | AST | 3PM | PRA | first 15: MIN | PTS | REB | AST | 3PM | PRA |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2023-24 | -1.23% | +0.03% | -0.06% | +0.07% | +0.05% | -0.11% | -1.83% | -0.14% | -0.21% | -0.18% | -0.14% | -0.27% |
| 2024-25 | -0.92% | +0.10% | +0.02% | +0.15% | +0.20% | +0.02% | -1.33% | -0.08% | -0.03% | -0.12% | +0.00% | -0.15% |
| 2025-26 | -0.99% | +0.02% | -0.02% | +0.06% | +0.10% | -0.11% | -1.29% | -0.31% | -0.25% | -0.33% | -0.26% | -0.57% |

**Result: PASS: candidate for promotion after the season-start freeze (Nov 3, user go).**
Settings: MIN_CARRY_WEIGHT=1.0, MIN_ROLE_RESET=None, scale_bench {'min_factor': 0.85}.
