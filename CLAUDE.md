# CLAUDE.md — NBA player prop projection model

Automated, self-improving **projection** model for NBA player props: PTS, REB, AST, 3PM, STL, BLK, TOV
and combos (PRA, P+R, P+A, R+A). Free data only. No betting odds as targets, no paid APIs.

**Design spec / source of truth:** [`docs/MODEL_SPEC.md`](docs/MODEL_SPEC.md). Read it before modeling work.
Where the user's instructions (summarized here) conflict with the spec, the user's instructions win.
Anything tagged **[SP]** in the spec is a placeholder that MUST be re-estimated from our own data.

## How to work
- **Do ONLY the current milestone, then STOP** and report results in plain language plus the key tables.
- Small, discrete changes. **Commit after each milestone.**
- Every upgrade replaces the running model ONLY if it beats it under the spec's promotion rules (Section 8.4).

## Non-negotiable rules
1. **Point-in-time only.** Every feature row has `asof_ts` = tip-off − 60 min (configurable). Injury
   status = last report with report time ≤ `asof_ts`. Spreads = last snapshot ≤ `asof_ts`.
   Never use hindsight availability (who actually played / box-score DNP lists).
   Keep the **"perturb future → features unchanged"** unit test passing (spec 8.1).
2. **Walk-forward only, 1-day embargo.** Tune parameters ONLY on 2021-22 and 2022-23. Report 2023-24,
   2024-25, 2025-26 as one-shot tests, **each season separately**.
3. **Model components, not totals:** FG2A, FG3A, FTA, makes, OREB, DREB, AST, STL, BLK, TOV.
   Points = 2·FG2M + 3·FG3M + FTM. Combos are summed within each simulation draw.
4. **Beat 3 baselines:** season-to-date avg, last-10 avg, and the structural padded/decayed baseline.
   Report MAE by stat AND by minutes bucket (all games; projected 24+ min).
5. **No DvP features and no hot-hand/streak features** unless added as feature-registry challengers.
6. Spread/total are **features only** (blowout risk, implied team total), never betting lines/targets.

## Architecture
- Python for all data/modeling (`nbaprops/` package, `scripts/` entry points, `tests/`).
- Historical backfill runs ONCE locally on the home PC. Daily automation runs on GitHub Actions
  (scheduled) and writes to Supabase Postgres. A Lovable dashboard later reads Supabase (read-only).
- Secrets: `.env` locally (gitignored); GitHub Actions secrets `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`.
- Model artifacts → Supabase Storage, versioned; keep the last 3 champions for rollback.
- Supabase free tier = 500 MB: store player-game rows and parsed features, not raw JSON. Raw pulls stay
  local under `data/raw/` (gitignored), versioned with fetch timestamps.
- GitHub cron is UTC and can be delayed: schedule with slack, make jobs idempotent, and store every
  projection version with timestamps.

## Data sources & constraints
- **stats.nba.com (nba_api): local backfill ONLY** (blocks cloud IPs). Rate limit ~1 req / 0.6 s with
  retries + backoff (`nbaprops/http.py`).
- **cdn.nba.com** live endpoints (scoreboard, boxscore, schedule, odds) for the daily cloud pipeline.
- **Official injury report PDFs** (2021-22+, ak-static.cms.nba.com, parsed with pdfplumber;
  `nbaprops/sources/injury_report.py`). Store PARSED rows with report timestamps, not PDFs. For backfill
  fetch only the slots needed (last report ≥ 30–60 min before each tip).
  - URL format: hourly `_HHAM.pdf` through 2025-12-21; 15-min `_HH_MMAM.pdf` from 2025-12-22.
    Missing slot = HTTP 403. Use the timestamp **inside** the PDF (an `_05PM` file is stamped 5:30 PM).
- **ESPN** public APIs: scoreboard; historical pregame spread/total (summary `pickcenter`, then core
  `odds`; skip "Live" providers). Untimestamped, probably closing lines → small known PIT violation.
- Fallback historical source: sportsdataverse releases on GitHub (no NBA odds there).
- Static arena table: coordinates, time zone, altitude flag.

## Plan
**Phase 1 — launch by Oct 20 (season opener)**
0. Smoke test of every daily source from GitHub Actions (`.github/workflows/smoke_test.yml`,
   manual trigger; `python -m scripts.smoke_test`). Historical spreads + injury URL pattern checks.
1. Local backfill 2021-22 → 2025-26 (no injury PDFs yet): player logs (traditional, advanced, tracking),
   team stats, schedule/rest/B2B/travel/tz/altitude, draft/age/height, spreads/totals (or spec §4 proxy).
   Load to Supabase; 5 player spot-checks vs Basketball Reference, row counts, DB size.
2. Structural baseline (no ML) per spec §1 & §5 with DEFAULT k_s, h_s; leakage test; test-season MAE vs
   season avg and last-10.
3. Minimal daily pipeline on Actions: overnight ingest + grade; morning injury + spreads + projections
   (placeholder P(play): Probable 0.93, Questionable 0.55, Doubtful 0.08, Out 0); log every live injury
   report with timestamps from day one.

**Phase 2 — in-season upgrades (in order)**
4. Injury-PDF backfill 2021-26; grid-tune k_s, h_s on 2021-23; promote only if better.
5. Status → P(play) logistic table (spec §3 strata); compare vs placeholders, then replace.
6. Two-stage minutes model (spec §2), margin draw + starter-minutes-loss curve, empirical return ramp.
   Target minutes MAE ≤ 4.6 (all games).
7. LightGBM component rate models (structural estimates as features) + teammate-out redistribution
   (§3) + team-level opponent/pace (§4). Targets (all games): PTS ≤ 4.45, REB ≤ 1.84, AST ≤ 1.30,
   3PM ≤ 0.84; must beat the structural baseline.
8. Monte Carlo simulation, 10,000 draws per player-game (§6); calibration report (CRPS, pinball,
   50/80% coverage within 2 pp, PIT, reliability). Afternoon rerun after injury updates.
9. Learning loop (§8): nightly error analysis, feature registry, champion/challenger with 14-day
   shadow, drift monitors, 2-week season-start promotion freeze, quarterly re-audit.
10. Supabase tables/views for Lovable (projections + distributions, P(over) at any line, accuracy over
    time, error by segment, model versions, manual line-entry table).

## Commands
- Setup: `py -3.12 -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt`
- Tests: `.venv/Scripts/python -m pytest -q`
- Smoke test: `.venv/Scripts/python -m scripts.smoke_test`
