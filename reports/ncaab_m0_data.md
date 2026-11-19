# NCAAM M0: data audit and market benchmark (2026-11-19)
Source: Supabase ncaab_games / ncaab_team_games / ncaab_lines_hist (nbaprops/ncaab/dataset.py). Season = ESPN year (2026 = 2025-26; 2027 = this season). Lines: real sportsbooks only (prediction sites teamrankings, numberfire, accuscore, betegy excluded), median across books; mostly closing, untimestamped (same known leak as NBA history).

## Coverage (D1 vs D1)

 season  final games  D1 v D1  box ok %  spread %  total %  opening %  median books  consensus only %  neutral %  poss/40
   2019         6049     5603     100.0      37.5     37.5        0.0           1.0              36.7       11.8     69.1
   2020         5767     5328      99.9      99.1     99.1        0.0           1.0              99.1        8.5     69.1
   2021         4285     3997     100.0      95.4     95.4        0.0           1.0              95.3       12.2     69.3
   2022         5966     5508     100.0      92.1     92.1        0.0           1.0              92.0       12.5     68.2
   2023         6222     5719     100.0      99.9     99.9        0.0          11.0               0.0       13.4     68.0
   2024         6243     5727      99.9     100.0    100.0      100.0          10.0               0.0       12.9     68.5
   2025         6292     5777      99.9      99.8     99.7       99.8           1.0               0.0       12.8     68.0
   2026         6300     5762     100.0      99.7     99.8       99.7           1.0               0.0       12.1     68.3
   2027         1032      779     100.0      97.3     97.3       97.3           1.0               0.0        7.8     70.2

## Market benchmark (closing consensus vs results, D1 vs D1)

The model has to beat these numbers (or find spots where it does) to have an edge.

 season  games  spread MAE  margin SD vs spread  home cover %  open spread MAE  close better than open by  total MAE  total SD  over %  win-prob Brier (spread->normal)
   2019   2103        8.85                11.27          51.2              NaN                        NaN      13.41     16.92    47.5                           0.1717
   2020   5282        8.89                11.45          50.5              NaN                        NaN      13.14     16.55    50.3                           0.1794
   2021   3812        9.16                11.68          49.9              NaN                        NaN      13.06     16.53    50.4                           0.1869
   2022   5072        8.79                11.28          48.6              NaN                        NaN      12.93     16.56    50.7                           0.1793
   2023   5714        8.80                11.12          51.5              NaN                        NaN      12.96     16.31    51.7                           0.1802
   2024   5725        8.84                11.18          50.2             8.88                      0.045      12.91     16.47    50.7                           0.1787
   2025   5763        8.79                11.19          49.9             8.90                      0.105      12.66     16.22    50.2                           0.1731
   2026   5744        8.94                11.27          49.1             9.07                      0.126      13.38     16.88    49.1                           0.1740
   2027    758        9.45                11.95          46.7             9.56                      0.113      13.37     16.86    47.1                           0.1270

## This season so far
779 D1 v D1 finals through 2026-11-18, 758 with a line.

## Margin SD around the spread, by spread size

               size    std
sb                        
(-0.1, 3.0]    9466  11.01
(3.0, 7.0]    13123  11.16
(7.0, 12.0]    9101  11.19
(12.0, 20.0]   5725  11.53
(20.0, 60.0]   2558  12.87
