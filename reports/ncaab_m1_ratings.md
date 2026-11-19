# NCAAM M1: ratings baseline (2026-11-19)

Point-in-time opponent-adjusted efficiency + tempo (nbaprops/ncaab/ratings.py; ridge least squares with recency decay and a regressed last-season prior; ratings for a date use earlier dates only). Tuned on [2020, 2022] (margin MAE), parameters `{'hl': inf, 'lam': 4, 'lam_p': 2, 'carry': 0.85, 'carry_p': 0.6}`. D1 v D1 games with a market line; lines are mostly closing.

## By season (2020, 2022 = tuning; 2023-2026 one-shot tests; 2027 = this season so far)

```
         games  model MAE  market MAE  model total MAE  market total MAE  |model - market|  weight on model gap  home bias model
season                                                                                                                          
2019    2017.0      9.427       8.813           13.690            13.344             3.122                0.011           -0.428
2020    5194.0      9.008       8.888           13.335            13.131             2.262                0.477           -0.514
2021    3733.0      9.352       9.096           13.398            12.988             2.420                0.270           -0.924
2022    4961.0      8.820       8.766           13.185            12.930             2.219                0.555           -0.552
2023    5588.0      9.021       8.789           13.244            12.949             1.895                0.063           -0.171
2024    5612.0      9.059       8.828           13.221            12.899             2.049                0.078           -0.604
2025    5647.0      9.043       8.759           13.002            12.657             2.009               -0.085           -0.243
2026    5639.0      9.183       8.928           13.771            13.368             2.031               -0.089           -0.599
2027     756.0     10.516       9.455           14.390            13.365             3.998               -0.133           -0.120
```

'weight on model gap' = how much of (model - closing line) shows up in the result (0 = the model adds nothing beyond the close, 1 = trust the model fully).

## Test seasons 2023-2026 by month

```
        games  model MAE  market MAE  model total MAE  market total MAE  |model - market|  weight on model gap  home bias model
month                                                                                                                          
Apr      39.0      8.318       8.077           15.227            14.135             2.155                0.232            0.384
Dec    3995.0      9.233       8.900           13.083            12.760             2.256               -0.114           -0.334
Feb    5528.0      8.812       8.710           13.207            12.938             1.430                0.117           -0.112
Jan    5844.0      8.860       8.642           13.361            13.084             1.711               -0.136           -0.979
Mar    2733.0      8.846       8.724           13.092            12.721             1.464                0.109            0.079
Nov    4347.0      9.712       9.225           13.700            13.188             3.193                0.034           -0.381
```

## Against the OPENING line (2024+)

```
         games  corr(gap vs open, line move)  gap >= 3 games  line moved toward model %  ATS at the open (gap >= 3) %
season                                                                                                               
2024    5612.0                         0.021          1019.0                     53.902                        51.241
2025    5647.0                         0.446          1130.0                     63.177                        53.097
2026    5639.0                         0.415          1024.0                     64.684                        51.953
2027     756.0                        -0.027           399.0                     48.810                        42.857
```

## Conclusions
- The ratings baseline is ~0.25 points of MAE behind the closing spread in every test season (9.02-9.18 vs 8.76-8.93)
  and ~0.3-0.4 behind on totals. Expected for box scores only: the close also knows injuries, lineups and sharp money.
- Against the CLOSE the model adds nothing (weight on the gap ~0 in 2023-26). In 2020 / 2022 it looked useful (0.5),
  but those "closing" lines are ESPN's consensus only, likely staler. Tuning on them is fine for the ratings, not for betting.
- Against the OPEN it has real information in 2025 and 2026: the model-vs-open gap correlates 0.42-0.45 with how the
  line moves, and when the gap is >= 3 points the line moved toward the model 63-65% of the time. ATS at the open on
  those games is 53.1% / 52.0% (break-even 52.4%): the market finds the same information by the close, so the bet has
  to be at the open, and the ratings alone aren't enough. 2024: weaker (corr 0.02, 54% moved our way); opens look
  normal (0.9 pts average move), so it's a real difference, not a data error.
- November is the weak spot (model 9.71 vs market 9.23) and this season is all November: 10.5 vs 9.5 so far, gap -> move
  correlation ~0. The prior (last season x 0.85) ignores roster turnover; that's M2's roster-continuity job.
- The model under-predicts home margins by ~0.4 points (home-court prior too tight): fix in M2.

Next (M2): roster continuity (player box scores) for the preseason prior, home court per team / altitude / travel,
four factors + Colley + rest as features, LightGBM residual model; then M3 = betting rule at the opening line.
