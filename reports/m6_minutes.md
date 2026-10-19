# Milestone 6: two-stage minutes model

Stage A P(plays) = Milestone 5 logistic (report-listed) / last-10-active-games share (others). Stage B minutes | plays = LightGBM median (quantile loss), with 0.1/0.9 companions; validation model 132 rounds; each test model's rounds by early stopping on its last training season (x1.1 for the refit): {'2023-24': 145, '2024-25': 139, '2025-26': 152}. Each test season fit on all earlier seasons. Graded like run_baseline (min >= 1, earlier game that season, DQ excluded). MAE in minutes; lower is better.

## Validation 2022-23 (fit on 2021-22): design choices

| variant | minutes MAE |
|---|---|
| A: LightGBM with spread **(chosen)** | 4.726 |
| B: spread-free LightGBM | 4.732 |
| B + blowout curve (sigma 14) | 4.759 |
| A + return ramp cap | 4.741 |
| structural minutes | 5.042 |

Return ramp cap not kept (no gain on validation).

## Margin vs spread (sigma check)

| season | SD of (margin + team spread) |
|---|---|
| 2021-22 | 13.72 |
| 2022-23 | 12.54 |
| 2023-24 | 13.60 |
| 2024-25 | 13.74 |
| 2025-26 | 14.07 |
| 2021-23 (tuning) | 13.15 |

Simulation uses sigma = 14 (user; spec placeholder 12).

## Blowout minutes-loss curve f(role, |margin|) (2022-23 residuals of the spread-free model)

| role (predicted min) | |margin| 0-5 | |margin| 5-10 | |margin| 10-15 | |margin| 15-20 | |margin| 20-25 | |margin| 25-100 |
|---|---|---|---|---|---|---|
| [0, 15) | +1.3 (n=971) | +1.3 (n=1,535) | +0.5 (n=1,386) | +0.2 (n=1,064) | +0.8 (n=808) | +2.6 (n=782) |
| [15, 24) | +0.3 (n=1,568) | +0.2 (n=2,359) | +0.2 (n=1,611) | +0.6 (n=886) | +0.6 (n=629) | +0.7 (n=624) |
| [24, 30) | +0.9 (n=1,096) | +0.7 (n=1,644) | +0.3 (n=1,105) | -0.7 (n=590) | -1.0 (n=462) | -2.8 (n=394) |
| [30, 60) | +1.8 (n=1,743) | +1.0 (n=2,551) | -0.2 (n=1,662) | -2.1 (n=940) | -3.7 (n=641) | -5.4 (n=586) |

## Empirical return-from-injury ramp (missed 10+ games; minutes / pre-absence dm15, 2021-23)

| games since return | median | mean | n |
|---|---|---|---|
| 0 | 0.78 | 1.17 | 427 |
| 1 | 0.84 | 1.38 | 375 |
| 2 | 0.91 | 1.52 | 337 |
| 3 | 1.00 | 1.63 | 303 |

## Test seasons

| season | set | n | structural | two-stage | 80% interval coverage |
|---|---|---|---|---|---|
| 2023-24 | all | 27,527 | 4.900 | **4.608** | 77.2% |
| 2023-24 | proj 24+ | 13,326 | 4.508 | **4.294** | 77.6% |
| 2023-24 | return from injury (games 0-2) | 670 | 4.993 | **4.431** | 74.0% |
| 2023-24 | |spread| >= 10 | 6,203 | 5.152 | **4.744** | 75.8% |
| 2023-24 | expected minutes, all roster players (P(play) x minutes) | 44,650 | 4.174 | **3.940** |  |
| 2024-25 | all | 27,585 | 4.908 | **4.541** | 79.1% |
| 2024-25 | proj 24+ | 13,340 | 4.402 | **4.183** | 79.7% |
| 2024-25 | return from injury (games 0-2) | 640 | 5.409 | **4.500** | 75.5% |
| 2024-25 | |spread| >= 10 | 6,440 | 4.922 | **4.516** | 79.7% |
| 2024-25 | expected minutes, all roster players (P(play) x minutes) | 45,380 | 4.196 | **3.909** |  |
| 2025-26 | all | 28,028 | 4.898 | **4.516** | 80.1% |
| 2025-26 | proj 24+ | 13,103 | 4.409 | **4.169** | 81.1% |
| 2025-26 | return from injury (games 0-2) | 598 | 5.314 | **4.319** | 78.6% |
| 2025-26 | |spread| >= 10 | 7,327 | 5.030 | **4.553** | 80.0% |
| 2025-26 | expected minutes, all roster players (P(play) x minutes) | 44,922 | 4.126 | **3.830** |  |

Target minutes MAE <= 4.6 on all games: **not met** (2023-24 4.608, 2024-25 4.541, 2025-26 4.516). Beats structural in every test season: **yes**.

## Top features (2025-26 model, gain)

| feature | share of gain |
|---|---|
| share240 | 51.2% |
| proj_min | 25.5% |
| dm5 | 5.0% |
| mates_exp | 2.4% |
| dm15 | 2.0% |
| min_l1 | 1.8% |
| dm2 | 1.7% |
| dstart | 1.2% |
| days_off | 0.8% |
| vac_out | 0.6% |
| team_spread | 0.6% |
| vac_G | 0.6% |
