# NCAAB model in ESPN Tournament Challenge (backtest, 2026-11-28)

Method: see the docstring of `scripts/ncaab_bracket_backtest.py`. Ratings frozen the day before the Round of 64; win probability = Phi(ratings margin / 11.03). Percentile = vs the public's brackets simulated from ESPN's Who Picked Whom rates (200,000 per year). 2021 missing (no archived pick table), 2020 no tournament.

## Percentile by year

| bracket                         |   2019 |   2022 |   2023 |   2024 |   2025 |   2026 |   avg |
|:--------------------------------|-------:|-------:|-------:|-------:|-------:|-------:|------:|
| ESPN crowd's bracket            |   70.2 |   66.1 |   57.6 |   93.8 |   84.2 |   68.9 |  73.5 |
| Higher seed (crowd breaks ties) |   68.5 |   71.4 |   66   |   92.9 |   83.5 |   67.5 |  75   |
| Model (favorite every game)     |   87.2 |   59.8 |   66   |   71.6 |   71.5 |   82.1 |  73   |
| Model (max expected points)     |   87.2 |   59.8 |   66   |   72.6 |   73.1 |   83.9 |  73.8 |

## Points (ESPN 10-20-40-80-160-320, max 1920)

| bracket                         |   2019 |   2022 |   2023 |   2024 |   2025 |   2026 |   avg |
|:--------------------------------|-------:|-------:|-------:|-------:|-------:|-------:|------:|
| ESPN crowd's bracket            |    770 |    590 |    450 |   1230 |   1260 |    850 |   858 |
| Higher seed (crowd breaks ties) |    760 |    620 |    470 |   1210 |   1250 |    840 |   858 |
| Model (favorite every game)     |    930 |    560 |    470 |    940 |   1080 |   1000 |   830 |
| Model (max expected points)     |    930 |    560 |    470 |    960 |   1100 |   1040 |   843 |

## Model bracket detail

|   year |   points |   percentile |   r64 |   r32 |   s16 |   e8 |   f4 | champ   | champ_hit   | f4_teams                                |
|-------:|---------:|-------------:|------:|------:|------:|-----:|-----:|:--------|:------------|:----------------------------------------|
|   2019 |      930 |         87.2 |    19 |    15 |     5 |    1 |    1 | Gonzaga | False       | Duke, Gonzaga, North Carolina, Virginia |
|   2022 |      560 |         59.8 |    22 |     9 |     2 |    1 |    0 | Gonzaga | False       | Baylor, Gonzaga, Kansas, Arizona        |
|   2023 |      470 |         66   |    23 |    10 |     1 |    0 |    0 | Houston | False       | Alabama, Tennessee, Houston, UCLA       |
|   2024 |      960 |         72.6 |    22 |    13 |     4 |    2 |    1 | Houston | False       | UConn, Arizona, Houston, Purdue         |
|   2025 |     1100 |         73.1 |    26 |    12 |     7 |    4 |    0 | Duke    | False       | Auburn, Florida, Duke, Houston          |
|   2026 |     1040 |         83.9 |    26 |    13 |     5 |    2 |    1 | Duke    | False       | Duke, Florida, Arizona, Michigan        |

## Moneylines on the real tournament games (model vs closing no-vig market, ESPN DraftKings line)

|      |   games | model picks right   | market fav right   |   model log loss |   market log loss | ML bets edge 3pp+   | ML bets edge 5pp+   |
|:-----|--------:|:--------------------|:-------------------|-----------------:|------------------:|:--------------------|:--------------------|
| all  |     375 | 70.9%               | 72.3%              |            0.531 |             0.52  | 217: -24.2u         | 139: -19.2u         |
| 2019 |      62 | 67.7%               | 72.6%              |            0.492 |             0.483 | 39: -4.5u           | 20: -3.2u           |
| 2022 |      63 | 65.1%               | 65.1%              |            0.651 |             0.613 | 30: -7.9u           | 21: -7.2u           |
| 2023 |      63 | 65.1%               | 68.3%              |            0.633 |             0.606 | 33: -7.7u           | 25: -5.6u           |
| 2024 |      61 | 73.8%               | 72.1%              |            0.549 |             0.541 | 47: -6.4u           | 30: -1.7u           |
| 2025 |      63 | 77.8%               | 79.4%              |            0.428 |             0.446 | 38: +3.4u           | 23: +0.3u           |
| 2026 |      63 | 76.2%               | 76.2%              |            0.431 |             0.43  | 30: -1.0u           | 20: -1.8u           |

## Each tournament

|   year | champion   |   champ_seed |   model_title_p |   public_title_p | model_top5                                                                |   public_med |   public_p90 |   public_p99 |     n_entries |
|-------:|:-----------|-------------:|----------------:|-----------------:|:--------------------------------------------------------------------------|-------------:|-------------:|-------------:|--------------:|
|   2019 | Virginia   |            1 |           0.193 |            0.084 | Gonzaga 28%, Virginia 19%, Duke 13%, Michigan State 7%, North Carolina 7% |          680 |         1000 |         1320 | nan           |
|   2022 | Kansas     |            1 |           0.055 |            0.082 | Gonzaga 27%, Arizona 9%, Baylor 8%, Houston 8%, Kansas 6%                 |          520 |          840 |         1160 | nan           |
|   2023 | UConn      |            4 |           0.04  |            0.024 | Houston 21%, Alabama 16%, Tennessee 10%, UCLA 9%, Texas 5%                |          430 |          580 |         1040 |   1.95917e+07 |
|   2024 | UConn      |            1 |           0.12  |            0.247 | Houston 24%, UConn 12%, Purdue 11%, Arizona 10%, Iowa State 6%            |          710 |         1160 |         1400 |   2.02019e+07 |
|   2025 | Florida    |            1 |           0.096 |            0.213 | Duke 23%, Auburn 19%, Houston 16%, Florida 10%, Tennessee 5%              |          900 |         1350 |         1590 |   1.96824e+07 |
|   2026 | Michigan   |            1 |           0.188 |            0.142 | Duke 26%, Michigan 19%, Arizona 12%, Florida 7%, Houston 6%               |          750 |         1160 |         1400 |   2.11497e+07 |
