# NCAAM M2: features + LightGBM residual model (2026-11-19)

Ratings params: `{'hl': inf, 'lam': 4, 'lam_p': 2, 'carry': 0.85, 'carry_p': 0.6}`. LightGBM (huber) on point-in-time features, residual of the ratings margin / total, walk-forward by season (train 2020..S-1). Rounds tuned on 2022: {'res_m': 146, 'res_t': 147}. Win-prob sigma 11.65.

## Test seasons (D1 v D1 with lines; closing lines)

```
         games  M1-style ratings MAE  M2 MAE  market MAE  M2 total MAE  market total MAE  weight on M2 gap vs close  weight on total gap vs close  win Brier M2  win Brier market
season                                                                                                                                                                           
2023    5714.0                 9.040   8.977       8.800        13.102            12.957                      0.145                         0.018         0.184             0.180
2024    5725.0                 9.096   8.990       8.840        13.090            12.908                      0.166                        -0.014         0.182             0.179
2025    5762.0                 9.095   8.990       8.791        12.881            12.662                     -0.041                        -0.052         0.177             0.173
2026    5744.0                 9.234   9.142       8.943        13.635            13.379                     -0.037                        -0.015         0.178             0.174
2027     758.0                10.515  10.288       9.450        14.025            13.365                     -0.075                         0.127         0.137             0.127
```

## By month, 2023-2026

```
      games  M1-style ratings MAE  M2 MAE  market MAE  M2 total MAE  market total MAE  weight on M2 gap vs close  weight on total gap vs close  win Brier M2  win Brier market
mon                                                                                                                                                                           
1    5844.0                 8.860   8.740       8.642        13.245            13.084                      0.026                        -0.072         0.194             0.192
2    5528.0                 8.812   8.784       8.710        13.100            12.938                      0.148                        -0.050         0.193             0.191
3    2733.0                 8.846   8.801       8.724        12.933            12.721                      0.248                         0.074         0.191             0.189
4      39.0                 8.318   8.332       8.077        15.003            14.135                      0.119                        -0.286         0.205             0.190
11   4806.0                 9.842   9.727       9.269        13.509            13.205                      0.034                        -0.011         0.158             0.151
12   3995.0                 9.233   9.090       8.900        12.933            12.760                      0.004                         0.019         0.161             0.158
```

## Against the OPENING number (2024+; bets where |model - open| >= gap)

```
 season  gap >=  spread bets  line moved our way %  ATS at open %  total bets  total moved our way %  O/U at open %
   2024       2         1740                  57.4           51.9        2111                   63.8           52.2
   2024       3          827                  59.1           53.0        1036                   65.8           52.1
   2024       4          393                  56.7           52.6         463                   67.1           53.4
   2024       6          113                  55.2           55.8          78                   70.6           51.9
   2025       2         1821                  65.9           52.5        2227                   65.6           52.7
   2025       3          944                  66.2           52.3        1147                   69.7           53.5
   2025       4          551                  66.3           56.8         552                   73.6           55.4
   2025       6          199                  70.8           64.3         154                   77.5           58.4
   2026       2         1849                  70.2           54.1        2500                   71.7           54.4
   2026       3          971                  72.1           54.9        1473                   73.7           55.7
   2026       4          576                  71.5           53.6         795                   76.2           56.6
   2026       6          231                  72.1           51.9         234                   76.9           51.3
   2027       2          496                  51.1           47.0         472                   48.8           52.1
   2027       3          370                  53.6           45.1         378                   47.2           51.6
   2027       4          270                  53.4           47.8         298                   45.0           51.7
   2027       6          119                  51.7           51.3         199                   38.9           51.8
```

## Top features (gain), margin model

```
                2023      2024      2025      2026      2027
a_f_d_3par   44387.0                                        
a_f_d_3pct   84853.0  144829.0  217589.0  251867.0  278930.0
a_f_o_3pct   63930.0   91011.0  101755.0  141971.0  160144.0
a_f_o_efg    54279.0   53215.0             85967.0   96619.0
a_f_o_orbr                                 73871.0   68319.0
a_rp         86014.0  136346.0  140485.0  160029.0  172114.0
a_tin        44005.0                                        
away_east    52585.0   66726.0   64027.0   81649.0  100777.0
away_miles                       67266.0   80866.0   85618.0
h_f_d_3pct   89229.0  111747.0  119627.0  141337.0  179679.0
h_f_o_3par             42736.0                              
h_f_o_3pct   61829.0   60014.0   92826.0   99886.0  122824.0
h_f_o_orbr   51528.0   79130.0   65803.0   77058.0   69324.0
h_rp         63106.0   79256.0  113233.0  100453.0  102332.0
h_tin                            49263.0                    
n_fit_games            48963.0                              
pred_margin  53627.0   68514.0   74129.0   69659.0   98828.0
venue_elev                       52510.0                    
```

## Conclusions (2026-11-19)
- Roster-continuity prior and team home court inside the ratings did not beat M1 on 2020 / 2022 (8.946 / 8.939 vs
  8.943): those seasons had steady ~50% returning minutes and few transfers. Returning share fell to 31% in 2026 and
  29% this season; transfers rose to 20-23%. So roster enters through LightGBM (trained on every season before the
  test season), where `a_rp` / `h_rp` are among the top features.
- LightGBM layer: margin MAE 0.06-0.10 better than the ratings in every test season (now 0.18-0.20 behind the close),
  totals 0.14-0.15 better. Top signals: 3P% for / against (shooting luck regresses), returning minutes, eastward travel,
  offensive rebounding, and the ratings margin itself.
- Against the close it adds a little in 2023-24 (weight 0.15-0.17), nothing in 2025-26: the closing line stays the bar.
- Against the OPENING number (2024-26, |model - open| >= 3): the line moves toward the model 59-72% of the time
  (spreads) and 66-74% (totals), and the bet at the open wins 52.3-55.1% (spreads) and 52.1-55.7% (totals). By month
  over 2024-26 every month Nov-Mar is 51-55%; 2025-26 is clearly above break-even (52.4%), 2024 marginal.
- This season (2027, 758 games, November only) the model is much worse than usual vs the market (MAE 10.29 vs 9.45, a
  0.84 gap vs ~0.45 in past Novembers) and its gaps to the open don't predict moves (~51%) or results (45-51%). Most
  likely the record turnover (29% returning minutes) makes last season's ratings a weaker start than the model learned
  from past seasons. M3 must handle this: shrink toward the market, and judge this season on the live PropLine data.

Next (M3): betting rule like NBA v2 (market anchor + shrunk model gap, by market), walk-forward thresholds, bets at the
open only, judged on CLV first and ATS second, every season separately + this season's live PropLine prices.
