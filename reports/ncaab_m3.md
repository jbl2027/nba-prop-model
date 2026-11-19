# NCAAM M3: betting rule at the opening number (2026-11-19)

Expected result vs the open = a + w x (model - open), fitted on earlier seasons only; bet when expected return at -110 >= threshold; one bet per game per market. 2024 is training only (no earlier opening lines).

## Spreads (fits a, w, sd by test season: {2025: (0.061, 0.188, 11.21), 2026: (0.142, 0.237, 11.26), 2027: (0.055, 0.272, 11.32)})

```
EV >=  season  bets  win %  units  ROI %  avg CLV pts  CLV+ %
   0%    2025   711   55.6   43.1    6.1         1.49    67.6
   0%    2026  1185   54.2   40.6    3.4         1.14    71.1
   0%    2027   440   45.7  -56.3  -12.8         0.05    52.4
   0% 2025-26  1896   54.7   83.7    4.4         1.27    69.9
   2%    2025   315   61.9   57.3   18.2         2.54    68.3
   2%    2026   622   53.9   17.5    2.8         1.70    73.6
   2%    2027   310   45.5  -40.8  -13.2         0.04    53.3
   2% 2025-26   937   56.6   74.8    8.0         1.98    71.9
   4%    2025   153   66.0   39.8   26.0         4.59    76.2
   4%    2026   329   50.5  -12.1   -3.7         2.28    72.2
   4%    2027   187   49.2  -11.4   -6.1         0.07    53.8
   4% 2025-26   482   55.4   27.7    5.8         3.01    73.5
   6%    2025    83   78.3   41.1   49.5         7.34    81.1
   6%    2026   194   55.2   10.3    5.3         3.34    74.1
   6%    2027   127   50.4   -4.8   -3.8         0.13    52.2
   6% 2025-26   277   62.1   51.4   18.5         4.54    76.2
```

EV >= 2%, 2025-26 by month:

```
     bets  win %  units  ROI %  avg CLV pts  CLV+ %
1    70.0   61.4   12.1   17.3         2.90    91.4
2    31.0   61.3    5.3   17.0         5.26    92.6
3    32.0   59.4    4.3   13.4         3.22   100.0
4     6.0   50.0   -0.3   -4.5         2.00   100.0
11  638.0   55.3   35.9    5.6         1.64    65.9
12  160.0   58.1   17.5   11.0         2.05    76.4
```

EV >= 2%, 2025-26 by side:

```
             bets  win %  units  ROI %  avg CLV pts  CLV+ %
away/under  270.0   54.1    8.7    3.2         2.37    62.1
home/over   667.0   57.6   66.1    9.9         1.83    75.9
```

## Totals (fits a, w, sd by test season: {2025: (0.99, 0.155, 16.56), 2026: (0.912, 0.23, 16.47), 2027: (0.866, 0.329, 16.69)})

```
EV >=  season  bets  win %  units  ROI %  avg CLV pts  CLV+ %
   0%    2025  3081   51.4  -57.0   -1.9         0.59    62.8
   0%    2026  2531   52.1  -11.9   -0.5         1.02    68.0
   0%    2027   371   50.7  -12.1   -3.3        -0.03    51.0
   0% 2025-26  5612   51.7  -68.9   -1.2         0.78    65.2
   2%    2025   731   56.1   51.7    7.1         1.19    70.8
   2%    2026  1028   52.0   -6.6   -0.6         1.52    74.8
   2%    2027   236   48.7  -16.5   -7.0        -0.22    46.2
   2% 2025-26  1759   53.7   45.1    2.6         1.38    73.2
   4%    2025    93   57.0    8.2    8.8         3.45    77.4
   4%    2026   302   56.3   22.5    7.5         2.09    80.3
   4%    2027   177   49.2  -10.9   -6.2        -0.34    43.0
   4% 2025-26   395   56.5   30.7    7.8         2.41    79.6
   6%    2025    26   65.4    6.5   24.8         6.08    87.0
   6%    2026    78   53.8    2.2    2.8         2.45    78.5
   6%    2027   123   52.0   -0.8   -0.7        -0.68    37.5
   6% 2025-26   104   56.7    8.6    8.3         3.36    80.7
```

EV >= 2%, 2025-26 by month:

```
     bets  win %  units  ROI %  avg CLV pts  CLV+ %
1   391.0   51.7   -5.4   -1.4         1.04    71.9
2   484.0   55.8   31.5    6.5         1.06    73.5
3   244.0   53.3    4.2    1.7         1.48    75.9
4     1.0    0.0   -1.0 -100.0         2.00   100.0
11  407.0   53.6    9.2    2.3         1.77    71.0
12  232.0   53.9    6.6    2.9         1.84    75.1
```

EV >= 2%, 2025-26 by side:

```
              bets  win %  units  ROI %  avg CLV pts  CLV+ %
away/under    42.0   59.5    5.7   13.6         3.83    77.5
home/over   1717.0   53.6   39.4    2.3         1.32    73.0
```

## Live check: this season's PropLine prices (2026-11-05 on, 622 D1 games with the model)

Bet line = sportsbook median at 10 AM ET on game day ('am') or at each book's first posting ('first'); close = Pinnacle's last pre-tip line. Same rule fits as the 2027 row above (fitted on 2024-26 ESPN opens), -110.

```
market bet at            fit  games  bets  win %  units  ROI %  avg CLV pts  CLV+ %
spread     am with intercept    579   233   40.9  -50.6  -21.7         0.45    66.7
spread     am   no intercept    579   237   40.3  -54.6  -23.1         0.44    66.7
spread  first with intercept    622   241   42.5  -45.3  -18.8         0.34    58.9
spread  first   no intercept    622   238   42.6  -44.2  -18.6         0.36    59.2
 total     am with intercept    579   131   56.9   11.3    8.6         0.17    53.6
 total     am   no intercept    579   165   55.5    9.7    5.9         0.51    60.6
 total  first with intercept    622   127   46.8  -13.4  -10.5         0.43    56.0
 total  first   no intercept    622   149   56.4   11.4    7.6         0.71    63.4
```

## Diagnosis of this season (2027)
- ESPN's "opening" spread for this season's games (stored by our daily job) equals the close 47% of the time vs ~30% in
  the backfilled seasons: it isn't a true opener. On the same games, the live PropLine snapshots (10 AM ET median ->
  Pinnacle close) show the model gap DOES predict spread moves (corr 0.28; ESPN field 0.02). So the 2027 rows of the
  history tables understate the model; this season is judged on PropLine data only (from 11/5).
- Starting-point alternatives (less carry, roster-based prior) all made this season worse: last season's ratings x 0.85
  remain the best start, so the November weakness isn't the prior.
- Live, spreads: the line moves our way (CLV+ 59-67%, +0.35-0.45 pts) but results are poor (40.9-42.6% on ~235 bets;
  41.6% on the 283 games with gap >= 3). With positive CLV the expected win rate is ~51-52%; this is ~3 SE below that:
  either bad luck or a November-specific problem. Not bettable until it's resolved by more data.
- Live, totals: 55.5-56.9% at the 10 AM line (131-165 bets, +6 to +9% ROI), CLV+ 54-61%.

## Verdict against the success criteria (docs/NCAAB_MODEL_PLAN.md)
| criterion | spreads | totals |
|---|---|---|
| positive CLV, 2025 and 2026 (at the ESPN open) | yes: 68-74% moved our way, +1.5-2.5 pts | yes: 71-80%, +1.2-2.4 pts |
| win rate > 52.4% at -110, 2025-26 (EV >= 2% / 4%) | yes: 56.6% (937 bets), +8.0% ROI | yes at 4%: 56.5% (395), +7.8% |
| positive CLV live (PropLine, this season) | yes: 59-67% | marginal: 54-61% |
| win rate > 52.4% live | NO: ~41% (n ~235) | yes: 55-57% (n 131-165) |

Recommendation: M4 = live paper tracking of both markets at the 10 AM ET line with real prices, graded on Pinnacle
close CLV and results, 2-3 weeks; nothing on the site or in posts until the user decides. ESPN's daily "open" field is
unreliable from 2026-27 on: use PropLine snapshots for openers.

## Moneylines, history (closing spread + closing moneyline, median across books; graded on wins)

```
                           rule EV >=  season     bets  win %  avg price  units  ROI %  dogs %
    A spread vs ML (model-free)    2%    2024 1295.000   59.5     -162.0  -49.2   -3.8     1.0
    A spread vs ML (model-free)    5%    2024  168.000   57.7     -135.0   -1.1   -0.6     2.0
           B model at the close    2%    2024 1248.000   61.1     -165.0  -14.7   -1.2     4.0
           B model at the close    5%    2024  224.000   56.7     -141.0   -2.8   -1.3     4.0
   (fit B: weight on model gap)   NaN    2024    0.104    NaN        NaN    NaN    NaN     NaN
    A spread vs ML (model-free)    2%    2025 1230.000   55.0     -145.0   25.1    2.0    14.0
    A spread vs ML (model-free)    5%    2025  285.000   45.3     -120.0   14.5    5.1    35.0
           B model at the close    2%    2025 1101.000   55.1     -145.0   12.0    1.1    16.0
           B model at the close    5%    2025  297.000   45.5     -120.0    4.4    1.5    35.0
   (fit B: weight on model gap)   NaN    2025    0.130    NaN        NaN    NaN    NaN     NaN
    A spread vs ML (model-free)    2%    2026  952.000   53.0     -135.0  -61.6   -6.5     6.0
    A spread vs ML (model-free)    5%    2026  225.000   53.3     -115.0   -1.0   -0.4    10.0
           B model at the close    2%    2026  881.000   53.2     -135.0  -72.8   -8.3     8.0
           B model at the close    5%    2026  218.000   50.5     -119.0  -14.8   -6.8    17.0
   (fit B: weight on model gap)   NaN    2026    0.124    NaN        NaN    NaN    NaN     NaN
```

## Moneylines, live this season (PropLine best price at 10 AM ET across sportsbooks, 403 D1 games; CLV = Pinnacle closing no-vig for our side - our price's implied probability)

```
                      rule EV >=  bets  win %  avg price  units  ROI %  dogs %  CLV pp  CLV+ %
  model rule (fair margin)    2%   217   36.9        125  -13.1   -6.0    56.0    0.10    44.4
  model rule (fair margin)    5%   132   31.1        152  -22.9  -17.4    61.0    0.26    45.5
  model rule (fair margin)   10%    51   19.6        365  -16.1  -31.5    86.0    1.31    52.9
market only (10 AM spread)    2%   121   39.7       -110    9.0    7.5    45.0   -0.04    45.4
market only (10 AM spread)    5%    45   28.9        550    9.6   21.2    76.0    1.70    71.1
market only (10 AM spread)   10%    17   35.3        600    7.1   41.7    82.0    2.76    88.2
```

## Moneyline verdict (2026-11-19)
- At the close (2024-26) there's no moneyline edge, model or no model: ROI -8.3% to +2.0% by season, and the model's
  gap gets only ~0.10-0.13 of the weight next to the closing spread. ESPN has no opening moneylines, so the bet-at-the-open
  test that works for spreads / totals can't be run on history.
- Live this season (10 AM best price -> Pinnacle close): the model's moneyline bets lose (-6% to -31% ROI, 56-86%
  underdogs, CLV ~0 and CLV+ 44-53%): the same weakness as this season's spreads, plus the moneyline's extra juice.
- Model-free "spread vs moneyline" mismatches at the best 10 AM price look interesting (5%+ EV: 45 bets, +21% ROI,
  CLV+ 71%) but it's a tiny sample of mostly long underdogs.
- So no moneyline rule for now. M4 tracks moneylines on paper anyway (the model's and the model-free mismatch) so
  there's live evidence by the review.
