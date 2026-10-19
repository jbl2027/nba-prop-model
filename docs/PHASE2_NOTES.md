# Phase 2 notes (branch phase2)

## Promotion plan (user, 2026-10-19)
1. **Wednesday (after opening night is graded):** tuned k_s/h_s (`reference/structural_tuned.json`, M4) +
   P(play) model (M5): logistic for report-listed players, **hours-aware** variant at both run times (chosen on
   2022-23), the model for every status including Probable (no placeholder swap), last-10-active-games share
   for players not on the report.
2. **~Weekend, after Wednesday runs cleanly:** Milestone 6 minutes model (checklist below).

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
- Live: `NBAPROPS_SIM: "on"` (needs `NBAPROPS_MINUTES_MODEL: lgbm`); ~3.5 s per slate locally, timing in the run
  summary only. Not stored yet: a distributions table comes with Milestone 10. Live recalibration uses the backtest's
  last window (`minutes_conformal_last`); the trailing live window needs stored q10/q90 and PITs (Milestone 9/10).
- The 2-sided margin draw uses SD 14 and the 2022-23 blowout curve (`reference/minutes_model.json`).

## Milestone 9 (live monitoring) list
- **Probable P(play) calibration by run time** (morning / pre-tip): mean P vs observed play rate, rolling;
  2025-26 test: the model was slightly worse than the 0.93 placeholder for Probable (pre-tip Brier 0.086 vs
  0.068, n ~ 600). Alert if it persists.
- Questionable calibration by run time (no drift seen in the parity check; keep watching).
- Morning P(play) for players not yet on the report (Brier 0.135-0.140 vs ~0.10 at pre-tip): report timing.
- Minutes interval coverage (target 80%) and bias by role.
- M8: trailing 60-game-date PIT recalibration per stat and minutes conformal factors, from stored live PITs.
- PTS >= 20 reliability: observed 2-6 pp above predicted in the 0.45-0.85 deciles, top decile 0.91 -> 0.85;
  PTS / PRA mean bias about -0.08 / -0.10 (sim mean below actual). Watch live.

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
