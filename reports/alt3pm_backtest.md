# Alt 3PM backtest (2026-10-30 to 2026-11-10)
Morning-run Monte Carlo distributions (replay to 2026-11-07, live from 2026-11-08); every 3PM alt rung at each book at the morning as-of; real sportsbooks only (PrizePicks alts excluded: no real price), P(play) >= 0.9, not low confidence; 1 unit at the offer's price. 14,659 player-rung-book offers, 191 players, 11 slates.

## Calibration by rung (every offer): does the simulation's P(k+) match reality?
       bets  hit %  model P %  implied %  units  ROI %  median price  price moved our way %  avg CLV pp
1+   2525.0   76.8       78.2       83.2 -205.3   -8.1        -530.0                   49.7       -0.07
2+   2798.0   52.8       51.9       57.9 -294.5  -10.5        -136.0                   49.6        0.05
3+   2851.0   31.5       29.1       34.5 -390.7  -13.7         219.0                   50.4        0.15
4+   2784.0   18.8       15.4       19.5 -323.1  -11.6         520.0                   51.7        0.16
5+   2044.0   10.5        9.4       12.7 -675.3  -33.0         900.0                   50.9        0.11
6+   1156.0    7.7        6.6        9.6 -501.6  -43.4        1200.0                   50.7        0.06
7+    369.0    6.8        5.2        8.3  -62.3  -16.9        1400.0                   50.3        0.02
8+     92.0    6.5        4.9        7.8  -22.4  -24.4        1400.0                   51.4        0.06
9+     31.0    0.0        3.4        6.5  -31.0 -100.0        1580.0                   54.2        0.06
10+     9.0    0.0        2.1        5.4   -9.0 -100.0        1900.0                    0.0       -0.40

## Bets the model likes (raw simulation)
             bets  hit %  model P %  implied %  units  ROI %  median price  price moved our way %  avg CLV pp
EV >= 0%   1302.0   36.6       37.9       35.7  154.5   11.9         230.0                   72.8        1.25
EV >= 5%    668.0   30.1       29.3       25.9  187.3   28.0         395.0                   74.5        1.47
EV >= 10%   407.0   27.3       24.7       20.7  187.3   46.0         555.0                   77.6        1.73
EV >= 20%   173.0   27.2       21.4       16.5  173.7  100.4         680.0                   78.9        1.94

By rung, EV >= 5% (raw simulation):

     bets  hit %  model P %  implied %  units  ROI %  median price  price moved our way %  avg CLV pp
1+   33.0   72.7       70.4       65.2    0.3    0.8        -235.0                   81.5        1.50
2+  131.0   46.6       49.5       44.8    3.7    2.8         135.0                   85.4        2.29
3+  172.0   29.1       30.3       26.6   13.1    7.6         340.0                   76.6        1.85
4+  171.0   21.1       18.9       16.3   31.9   18.7         750.0                   72.9        1.18
5+  102.0   16.7       15.8       13.3   35.0   34.3         820.0                   69.5        0.75
6+   45.0   22.2       12.9       10.5   65.9  146.4         950.0                   55.8        0.54
7+   12.0   25.0        9.1        7.5   39.5  329.2        1220.0                   58.3        0.64
8+    2.0    0.0        6.5        5.0   -2.0 -100.0        1900.0                  100.0        1.85

## Bets the model likes (simulation shrunk 40/60 toward the book's implied)
             bets  hit %  model P %  implied %  units  ROI %  median price  price moved our way %  avg CLV pp
EV >= 0%   1302.0   36.6       37.9       35.7  154.5   11.9         230.0                   72.8        1.25
EV >= 5%    324.0   27.2       23.1       18.9  199.4   61.5         600.0                   78.4        1.77
EV >= 10%   112.0   27.7       19.6       14.4  154.4  137.8         750.0                   76.8        1.84
EV >= 20%    18.0   22.2       16.3       10.1   32.2  178.9        1110.0                   83.3        2.41

By rung, EV >= 5% (simulation shrunk 40/60 toward the book's implied):

    bets  hit %  model P %  implied %  units  ROI %  median price  price moved our way %  avg CLV pp
1+   3.0   33.3       46.3       38.7   -1.4  -47.9         210.0                  100.0        1.65
2+  40.0   40.0       41.3       34.8    0.5    1.2         177.0                   81.8        2.47
3+  92.0   31.5       29.1       24.0   23.3   25.3         395.0                   80.3        2.37
4+  95.0   23.2       18.1       14.6   53.9   56.7         750.0                   77.9        1.51
5+  57.0   17.5       15.2       11.9   25.1   44.0        1000.0                   84.0        1.32
6+  26.0   30.8       13.4       10.1   70.6  271.5        1060.0                   64.0        0.96
7+   9.0   22.2        9.1        7.1   29.5  327.8        1240.0                   55.6        0.65
8+   2.0    0.0        6.5        5.0   -2.0 -100.0        1900.0                  100.0        1.85

## Best book per player-rung, raw EV >= 5% (one bet each)

    bets  hit %  model P %  implied %  units  ROI %  median price  price moved our way %  avg CLV pp
1+  17.0   70.6       67.1       61.7   -0.3   -1.6        -234.0                   76.9        1.45
2+  57.0   36.8       48.0       42.9   -9.7  -17.1         145.0                   85.4        2.89
3+  83.0   21.7       28.8       25.0  -12.0  -14.5         360.0                   79.7        1.85
4+  83.0   18.1       17.7       15.0    4.9    5.9         750.0                   75.8        1.16
5+  56.0   16.1       13.4       11.1   19.6   35.0        1000.0                   79.1        0.73
6+  20.0   20.0       12.1        9.7   23.8  119.0        1050.0                   68.4        0.74
7+   8.0   25.0        8.5        6.7   26.0  325.0        1320.0                   62.5        0.69
8+   2.0    0.0        6.5        5.0   -2.0 -100.0        1900.0                  100.0        1.85

All: {"bets": 326, "hit %": 24.8, "model P %": 27.0, "implied %": 23.6, "units": 50.2, "ROI %": 15.4, "median price": 504, "price moved our way %": 78.4, "avg CLV pp": 1.54}
