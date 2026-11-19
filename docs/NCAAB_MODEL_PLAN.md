# NCAAM main-lines model: plan (2026-11-19)

Base: the user's research `NCAAM Free Data Predictive Modeling.md` (possessions, four factors, Massey/Colley opponent
adjustment, garbage-time filter, HCA + travel, roster continuity, XGBoost spread / logistic ML / tempo x efficiency
totals, spread -> ML via a normal CDF, fractional Kelly). Separate from everything NBA. Same discipline as the NBA model:
point-in-time features only, walk-forward with a 1-day embargo, one milestone at a time, promotion only on the user's go.

## Data (M0 done: `nbaprops/ncaab/dataset.py`, `reports/ncaab_m0_data.md`)
- 2019-2027 from Supabase (train/serve parity: the same tables the daily job fills): 48k final games, 100% box scores.
- Lines: ESPN pickcenter mixes in prediction sites (teamrankings, numberfire, accuscore, betegy): excluded. Real-book
  closing lines: 2019 only 37% of games, 2020-22 ESPN consensus only, 2023-26 ~100% (2023-24 ~10 books), opening
  numbers 2024-26. Live PropLine snapshots from 2026-11-05 (10 books incl. Pinnacle, open -> close): the clean CLV test.
- Market bar (closing, D1 v D1): spread MAE ~8.8, margin SD ~11.2 around the spread, total MAE ~13.0, close beats
  open by only 0.05-0.13 pts of MAE. A box-score model alone will not beat the close overall; the edge has to come from
  where it disagrees with the OPENING number and the line then moves its way.

## Splits
Tune on 2020 and 2022 (2019 too thin on lines, 2021 = COVID season: kept for training, not for tuning). One-shot
tests 2023, 2024, 2025, 2026, each reported separately. 2027 (this season) = live paper tracking.

## Milestones (each ends with a report; stop for the user)
- **M0 data + benchmark** (done).
- **M1 ratings baseline**: opponent-adjusted offense / defense per possession and tempo (ridge least squares =
  Massey on efficiency, with home court, recency decay, last season's rating regressed to the mean as the prior),
  -> predicted margin + total. Report MAE vs the closing line by season and month (November is where priors matter).
- **M2 features + ML**: four factors (adjusted), Colley, rest, travel (venue coordinates table), roster continuity
  (player box scores, loaded locally), conference / neutral, then LightGBM residual model on top of M1; normal-CDF
  moneyline with a fitted sigma; totals = tempo x efficiency + model. Garbage-time PBP filter = challenger if time allows.
- **M3 betting strategy**: like the NBA v2 rule: market anchor + shrunk model gap, walk-forward; bets vs the opening
  number, judged on closing-line value first, ATS second, every test season separately + this season's PropLine data.
  Success = positive CLV in each test season with opening data (2024-26) and live, and ATS > 52.4% at -110 overall.
- **M4 live** (built 2026-11-19, sql/048 + ncaab_model.yml): daily pipeline (projections before tip, pg_cron / lines.yml, Supabase tables), paper-tracked 2-3 weeks,
  then site / posts only on the user's go.
