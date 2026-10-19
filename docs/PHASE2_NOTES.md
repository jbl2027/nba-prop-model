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
6. Open question before step 4: `BENCH_SCALE_DOWN` (teams over 240 scaled, 28+ min fixed) was tuned on
   structural minutes. M6 already models the 240-minute competition (`share240`, `mates_exp`). Re-test bench
   scaling on M6 minutes before keeping both on.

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
- M6 80% minutes intervals: coverage 77.2% (2023-24), 79.1%, 80.1%. Handle interval calibration in M8
  (conformal or quantile recalibration), not by retuning M6.
- The blowout minutes-loss curve f(role, |margin|) and margin sigma (observed 12.5-14.1, use 14) are saved in
  `reference/minutes_model.json` for the simulation's margin draw.

## Milestone 9 (live monitoring) list
- **Probable P(play) calibration by run time** (morning / pre-tip): mean P vs observed play rate, rolling;
  2025-26 test: the model was slightly worse than the 0.93 placeholder for Probable (pre-tip Brier 0.086 vs
  0.068, n ~ 600). Alert if it persists.
- Questionable calibration by run time (no drift seen in the parity check; keep watching).
- Morning P(play) for players not yet on the report (Brier 0.135-0.140 vs ~0.10 at pre-tip): report timing.
- Minutes interval coverage (target 80%) and bias by role.

## Live parity gaps to close when M7 is promoted
- Travel km, time-zone shift and altitude for today's games need the venue (scheduled `games` rows have none):
  take the venue from the ESPN scoreboard event when inserting the scheduled row.
