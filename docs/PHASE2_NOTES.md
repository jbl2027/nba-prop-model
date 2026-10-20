# Phase 2 notes (branch phase2)

## Promotion plan (user, 2026-10-19)
1. **Wednesday (after opening night is graded):** tuned k_s/h_s (`reference/structural_tuned.json`, M4) +
   P(play) model (M5): logistic for report-listed players, **hours-aware** variant at both run times (chosen on
   2022-23), the model for every status including Probable (no placeholder swap), last-10-active-games share
   for players not on the report.
2. **~Weekend, after Wednesday runs cleanly:** Milestone 6 minutes model (checklist below).

## Merge = no behaviour change (prepared 2026-10-19; merge only on the user's go)
- Every Phase 2 change is behind a flag (`nbaprops/flags.py`); every default reproduces main. Verified by
  `python -m scripts.flag_parity`: morning + pre-tip replays of 2024-12-25 (noon tip), 2025-03-03 and 2026-01-15 with
  every `NBAPROPS_*` variable unset, main's code vs phase2's: identical projections, every column, exact floats.
  The same check runs on Actions (`model_check.yml`, job `flag-parity`, main checked out beside phase2).
- What still differs with all flags off: `requirements.txt` adds lightgbm (install +2 s); live history also reads
  `player_games.starter` and bios `birthdate` (unused unless a model flag is on); new tables are only touched by
  flagged code. No SQL is needed for the merge itself.

| flag | turns on | when | needs |
|---|---|---|---|
| `NBAPROPS_TUNED_KH: "on"` | M4 tuned padding / half-lives | Wednesday | - |
| `NBAPROPS_PPLAY: m5` | M5 hours-aware P(play) (report-listed players) | Wednesday | - |
| `NBAPROPS_MINUTES_MODEL: lgbm` | M6 minutes (champion from Storage) | weekend | sql/006, champion published |
| `NBAPROPS_VENUE: "on"` | venue on today's scheduled `games` rows | with M6 | - |
| `NBAPROPS_RATES_SHADOW: "on"` | M7 shadow rows | with M6 | rates artifacts |
| `NBAPROPS_SIM: "on"` | M8 distributions stored | with M6 | sql/008 |
| `NBAPROPS_MONITOR: "on"` | M9 nightly loop | with M8 | sql/008 + sql/009 |
| `NBAPROPS_REPLAY_FIDELITY: "on"` | replay fixes (skip tipped games, report-only players) | replays / model_check | - |

- Live M5 details (`nbaprops/pplay.py`; design code shared with `scripts/pplay_model.py` / `pplay_runtime.py`):
  coefficients = the hours-aware model refit on 2021-26 (`reference/pplay_runtime.json`: `features`, `coef`);
  days listed from the stored `injury_reports` rows of the team's earlier games (last row <= tip - 60); ESPN-roster
  flags (teams the report does not cover yet) keep the placeholder table (the model never saw them); Out -> ~0.0005.

## Milestone 6 promotion checklist
1. Apply `sql/006_models_bucket.sql` (private Storage bucket `models`).
2. Publish a champion: `python -m scripts.train_minutes` (home PC, phase2 venv; needs the local backfill).
   Artifacts: `models/minutes/<version>/q10.txt q50.txt q90.txt meta.json`, pointer `models/minutes/champion.json`
   (last 3 kept; `artifacts.rollback(store, "minutes")` moves the pointer back).
3. Merge; `requirements.txt` gains `lightgbm` (pip cache: install 16 s -> 18 s on Actions).
4. Turn it on in `.github/workflows/daily.yml`: `NBAPROPS_MINUTES_MODEL: lgbm` (unset / `structural` = off).
   The run summary then shows `minutes model | lgbm <version> (data through ...)`.
5. Watch the first live day: minutes MAE by version in the overnight summary vs the structural minutes.
6. `BENCH_SCALE_DOWN` re-tested on M6 minutes (`scripts/bench_scale_m6.py`, `reports/m6_bench_scale.md`): rule fixed
   in advance (2022-23: lower PTS, REB, AST, 3PM and PRA MAE) passes -> stays on with M6. Same pattern as on
   structural minutes: every prop stat better in every season, minutes MAE +0.04-0.08 worse, projected-24+ group
   about flat (PTS/PRA slightly worse there in the tests).
7. Fixed before go-live (found by the M7 parity check): live history did not load `player_games.starter`, so the
   M6 feature `dstart` was 0 for everyone live (training: decayed start rate). `projector.PG_COLS` now has it.
8. Champion published to Storage (`minutes/20261019T224526Z`); Actions path test: `.github/workflows/model_check.yml`
   (separate from daily.yml; replays only).

### Retrain cadence (recommendation)
- **Monthly** full retrain (first Monday), plus a forced retrain when a Milestone 9 drift alert fires.
  The model is trained on 5 seasons (~140k games played); a month adds ~3%, so weekly retrains would change
  little. Rounds re-chosen each time (early stopping on the last season).
- Retraining needs the historical as-of injury reports, which are local only, so it runs on the home PC
  (~75 s: 55 s features + 19 s fit) and publishes to Storage; no Actions minutes. Once a season of live
  as-of reports is stored in Supabase, the retrain can move to an Actions job.

### Actions runtime / minutes impact
- Install: +2 s (lightgbm wheel, cached).
- Morning / pre-tip runs: +10-16 s (per-player feature loop over the full history + model load ~5 MB + predict;
  measured +16 s locally, where the same replay is ~2x slower than on Actions).
- A slate run that crosses a minute boundary bills one extra minute: at most +2 billed minutes per game day,
  ~+50-60 per month. Projected daily.yml ~860-960/month + lines.yml ~750 => ~1,610-1,710; trimming
  daily.yml's overnight no-op runs after opening night (planned) recovers ~90.

## Milestone 8 (distributions / calibration)
- Simulator: `nbaprops/simulate.py` (shared by `scripts/simulate_m8.py` and live `nbaprops/pipeline/sim_live.py`);
  parameters `reference/sim_params.json`; report `reports/m8_simulation.md` (+ `m8_calibration.csv`, `m8_reliability.csv`).
- Fitted on 2022-23 by method of moments with actual minutes; validation (2022-23 from Feb 1) chose per-player
  dispersion (CRPS ratio 0.9998: a tie, kept per the rule) and the always-on PIT recalibration (coverage error
  0.65 pp vs 1.12 pp for the spec's > 3 pp trigger). Caveat: the trigger comparison was added after a 500-draw dev
  run showed PRA / P+R 80% coverage at 77.9-78.3% on the tests (decided on 2022-23 only, but not blind).
- M6 80% minutes coverage fixed by trailing-window split conformal (77.1% -> 79.9% in 2023-24).
- Live: `NBAPROPS_SIM: "on"` (needs `NBAPROPS_MINUTES_MODEL: lgbm`); ~3.5 s per slate locally (~2.5 s on Actions).
- Stored (sql/008): `projection_dists`, one row per projection version x player-game (players with P(play) >= 1%):
  integer p10/p25/p50/p75/p90 and mean x10 for the 12 stats, and per stat the survival window P(X >= k) in basis
  points where 0.1% < P < 99.9%. View `v_prop_probs`: P(over) / P(under) / P(push) for EVERY collected prop line
  (opening, moves, closing; also lines collected after the run), from the projection version in force at the line's
  fetch time; `v_projection_dists` = long form. Probabilities are conditional on playing (props void otherwise).
  Accuracy vs the full CDF: <= 0.1 pp (window clip) + 0.01 pp (rounding); tested on DuckDB (`tests/test_distributions_sql.py`).
- Recalibration live: minutes conformal factors + per-stat PIT maps (always on, as chosen on 2022-23). Starts from the
  backtest's last 60 game dates (`sim_params.json` `recal_last`, through 2026-06-13); the nightly monitor replaces it
  with the live trailing 60 game dates once >= 20 dates and >= 2,000 graded pre-tip rows exist (`sim_recal`).
- The 2-sided margin draw uses SD 14 and the 2022-23 blowout curve (`reference/minutes_model.json`).

## Milestone 9 (learning loop, phase2; `NBAPROPS_MONITOR=on`, sql/008 + sql/009)
Nightly after overnight grading (`nbaprops/monitor.py`; every step try/except, never fails the overnight job):
1. **Distribution grading** -> `dist_grades`: latest pre-tip distribution per player-game, randomized PIT (served and
   raw = inverse recalibration map), CRPS on the integer grid.
2. **Error analysis by segment** -> `monitor_daily` (additive sums; any rolling window = a sum): bias / MAE / RMSE by
   stat for all, projected-minutes bucket, position, home/away, confidence, on the report, team changer, |spread|
   bucket (pre-tip; morning and the M7 shadow overall only); 50% / 80% coverage, CRPS, PIT deciles, mean bias of the
   distribution by minutes bucket; P(stat >= line) reliability deciles (PTS >= 20, REB >= 8, AST >= 6, 3PM >= 2,
   PRA >= 30); P(play) calibration by status and run time.
3. **Watch list** (from Milestones 5 / 8): daily 50% / 80% coverage by stat (target +- 2 pp), PTS >= 20 reliability
   (bin off by > 5 pp or ECE > 0.03), distribution mean bias PTS / PRA (> 0.25 / 0.30; backtest -0.08 / -0.10),
   Probable / Questionable / Doubtful P(play) by run time (> 4 pp), minutes interval coverage (MIN in the coverage
   rows), morning not-yet-listed players (pplay level `not listed`).
4. **Drift monitors** -> `model_alerts` (14-day window, pre-tip, champion version family): spec 8.5 alert + forced
   retrain at |bias| > 0.5 SD or 80% coverage outside 75-85%; warnings for the watch list, significant bias
   (|t| > 3 and > 0.1 SD) and MAE > 110% of the backtest reference (not checked during the freeze);
   `retrain_due` (M6 champion has no data from the last 35 days of play) and `audit_due` (> 92 days). An alert stays
   open until its condition clears. Open alerts are listed in the overnight run summary.
5. **Champion / challenger**: M7 shadow scored nightly with `scripts/shadow_report.evaluate` -> `challenger_status`
   (keep champion | frozen | eligible). Never automatic: "eligible" raises an info alert; the user decides.
6. **Season-start freeze**: no promotion before 2026-11-03 (`reference/learning_loop.json`: season_start + 14 days);
   enforced by the challenger decision, `shadow_report` and `monthly_retrain` (no publish unless `--force`).

Home PC (needs the local backfill). Reminders: `powershell -ExecutionPolicy Bypass -File scripts\install_reminders.ps1`
creates two Windows tasks (first Monday of Nov-Jun at 10:00; first Monday of Jan/Apr/Jul/Oct at 10:30) that open a
window and run the job on "y"; the nightly `retrain_due` / `audit_due` alerts are the backstop.
- **Monthly M6 retrain**: `python -m scripts.monthly_retrain` (sync the season from Supabase, injury PDFs, candidate
  vs champion on the last 14 days, publish only if mean pinball is not higher and no quantile is > 1% worse; outside
  the freeze). `--dry-run`, `--sync-only`, `--force`. Report: `reports/retrain_<date>.md`.
- **Feature registry** (`reference/feature_registry.json`): every M6 / M7 feature in exactly one group with a daily
  source (`python -m scripts.feature_registry --check`, also a test). Acceptance (spec 8.3): `--evaluate GROUP
  --model minutes|rates [--candidate cols]` on the last 4 monthly folds: better in >= 3 of 4 AND game-clustered
  bootstrap p < 0.05.
- **Quarterly re-audit**: `python -m scripts.feature_audit` (permutation importance on the last 4 monthly folds; mean
  delta <= 0 -> `drop_candidate`; nothing removed automatically). Report: `reports/feature_audit_<date>.md`.

## Milestone 7: shadow mode (user, 2026-10-19)
- Blend design came after seeing first test results, so M7 runs live in **shadow mode** only (~2 weeks), promoted
  only if it wins on live data (spec 8.4). BLK's 0.001 test miss accepted; one minutes number for every stat.
- On: `NBAPROPS_RATES_SHADOW: "on"` in daily.yml (with `NBAPROPS_MINUTES_MODEL: lgbm`). Artifacts:
  `scripts/train_rates.py` -> Storage `rates/<version>/` (9 component models + meta with choice, features, tuned k/h).
- Rows: same `projections` table, `run_id` + `~m7`, `run_kind` = `shadow` (replays `replay_shadow`), `model_version`
  + `+m7-rates-<version>`; same minutes / P(play) / status as the champion row, only the rates differ. Dashboard views
  read `run_kind = 'live'` only, so shadow rows never show. Overnight grades them like any version.
- A shadow failure never blocks the champion (logged in the run summary as `M7 shadow`).
- Compare: `python -m scripts.shadow_report` (pairs champion / shadow per player-game, last version before tip;
  >= 14 days, >= 1,500 player-games, overall relative MAE lower with game-clustered bootstrap p < 0.05, no stat
  worse by > 1%; CRPS replaces MAE once Milestone 8 distributions run live).
- Live parity (two replays vs the training frame, `NBAPROPS_DUMP_FEATURES`): every feature identical except where
  the 5:30 PM report differs from the tip-60 report used in training (teams with the same report match exactly) and
  2 players with tiny rate differences from Supabase vs local box rows.
- Venue gap fixed: `inputs.slate` takes the venue from the ESPN scoreboard event (unknown -> home arena), scheduled
  `games` rows carry it, and today's travel / time zone / altitude / rest_diff come from `tables.team_context`.
- Replay fixes: games that tipped before the replay's as-of are skipped (they were history AND targets), and replay
  rosters add report-only (inactive) players resolved by name, as the live ESPN roster lists them.
