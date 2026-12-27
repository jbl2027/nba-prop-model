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
7. **Train/serve parity.** Model features may only use stats the daily cloud pipeline can obtain
   every day. The daily box-score source is ESPN, so **no features from stats.nba.com-only data**
   (tracking: potential assists, rebound chances; hustle stats; stats.nba.com advanced tables).
   Compute usage, possessions and pace from box-score components (FGA, FTA, OREB, TOV, MIN).
   stats.nba.com backfill data may still be stored, for research only.
8. **IDs:** join nba_api (historical) and ESPN (live) only through the crosswalk
   (`reference/player_xwalk.csv`, `reference/game_xwalk_<season>.csv`, built by
   `scripts/build_crosswalk.py`). Unmapped players/games are logged in `reference/xwalk_unmapped.csv`,
   never dropped silently.

## Known leaks
- **ESPN historical spreads/totals (accepted for Phase 1).** ESPN's historical pregame lines carry no
  timestamp and are most likely closing lines, i.e. slightly after `asof_ts`. Accepted as a small known
  leak for backfill/training. From opening night every live spread/total snapshot is stored with its
  fetch timestamp, and features use the last snapshot ≤ `asof_ts`. Phase 2 challenger: ESPN-closing-line
  version vs the net-rating/pace proxy (spec §4.2); keep whichever wins out-of-sample.

## Known ESPN data gaps (found building the 2025-26 crosswalk)
- 4 of 1,321 2025-26 games (all playoffs, e.g. ESPN 401869402) return 404 from every ESPN summary
  endpoint tried → no ESPN box score. The daily pipeline must retry, then fall back (cdn.nba.com) or flag.
- ESPN sometimes lists a player as an id-less `"--"` row with blank stats even though he played
  (Lachlan Olbrich: 22 of 37 games). Daily ingest must reconcile player points vs team score and flag
  mismatched games instead of trusting the box.

## Data quality gate (`nbaprops/quality.py`; daily ingest AND backfill)
- Checks per team-game: player points sum == team score; no player with minutes in a reference
  source (nba_api in backfill, cdn.nba.com if reachable) but blank/missing/id-less on ESPN; box exists.
- On failure: retry ESPN later (backfill: re-download at most every 12 h), then cdn.nba.com fallback
  if available (replace that team's rows when cdn reconciles). Otherwise the whole team-game keeps
  `dq_flag = true` → **excluded from training and grading** until fixed.
- Every issue goes to the `data_quality` table (status open/fixed, resolution, attempts).
- A missing ESPN box score after retries is logged and skipped; it never blocks the pipeline.
- NBA Cup final: ESPN-only game (`nba_cup_final = true`, no nba_game_id). Real game for rest/fatigue,
  but not in official season stats (Basketball Reference / nba_api omit it).

## Opening night / cold start (structural model, `nbaprops/structural.py`)
- Season carryover = previous season's decayed estimate + 25% pull toward the prior (spec §1.5), BUT
  minutes restart from a long-memory average (h = 20 games, all game types, × 0.95; tuned on 2022-23
  only, `scripts/tune_min_carry.py`). The spec's 2-game minutes memory alone carried end-of-season /
  playoff minutes into opening night and lost to a plain last-season average (`reports/m3_cold_start.md`).
- Early-season role changes lag (carryover counts like ~3.4 games; BENCH_SCALE_DOWN squeezes players just under 28).
  Challenger (off; `reports/m3_minutes_role.md`, `scripts/backtest_minutes_role.py`): MIN_CARRY_WEIGHT = 1 + scale floor
  0.85 passes the adapted 8.4 checks on 2023-26 (MIN -1%, first 15 games -1.3 to -1.8%; props ~flat). Promotion only after
  the season-start freeze (2026-11-03) on the user's go, and only if M6 minutes (phase2) is not promoted instead.
- Team changers (spec §1.3, mandatory): first 15 games with a new team (row team vs team of last game
  played; current team comes from the ESPN roster) -> padding × 0.5, half-lives × 0.7.
- No-history players: position-average rates; minutes prior by draft bucket (lottery / rest of 1st /
  2nd / undrafted) fitted on 2021-25 rookies' first 10 games -> `reference/structural_params.json`.
- Confidence on every projection: low = < 10 career games, team-changer first 5 games, or within 3
  games of returning from a 10+ team-game absence; medium = < 5 games this season or team-changer
  games 6-15; else normal.

## Daily pipeline (`scripts/daily.py`, `.github/workflows/daily.yml`, `nbaprops/pipeline/`)
- **Phase 2 merged into main and promoted 2026-11-03 (user go):** daily.yml sets NBAPROPS_TUNED_KH=on (M4),
  NBAPROPS_PPLAY=m5 (M5), NBAPROPS_MINUTES_MODEL=lgbm (M6 champion `models/minutes/20261019T224526Z`, trained 2021-26).
  Gate: parity (all flags off == main, 5 dates incl. 2026-10-28 / 11-01) + live-season replay 10/20-11/2
  (`scripts/season_replay.py`, `reports/season_replay_2026.md`: minutes MAE -5.5%, every stat better overall, low
  confidence PTS -4.6%; projected 24+ about flat; bets statistically tied). First live run: 2026-11-03 pre-tip.
  Rollback = remove those env lines. M7 rates SHADOW on from 2026-11-06 pre-tip (user go; NBAPROPS_RATES_SHADOW, verdict
  ~11/20 via scripts.shadow_report, promotion only on the user's go). Still off: M9 monitor, venue.
  M8 go-live check (2026-11-07, `scripts/m8_replay.py` + `scripts/m8_sql_check.py`, `reports/m8_golive_2026.md`): sim
  probabilities are overconfident at book lines, so sql/007 blends P = 0.4 x simulation + 0.6 x that offer's no-vig
  (PrizePicks 50/50; fitted 10/25-10/31, tested 11/1-11/6); probability edge >= 5 pp. Through the real SQL 10/25-11/6:
  projection edges -0.5% ROI / 70% CLV, blended M8 +5.7% / 77% on 41% fewer props. NBAPROPS_SIM=on in daily.yml since
  2026-11-07 night (user go; SQL re-run done; first live run 11/8 early/morning). Rollback = remove that env line.
  From 2026-11-08 only probability edges count: a projection-gap fallback (no distribution / one-sided price) gets no
  edge_ratio, so it is never flagged or shown (user 2026-11-12; 9 picks, -5.5u); earlier dates keep projection edges.
  Site curve: `v_player_dists.pmf` (sql/031 = sql/033, 2026-11-08): raw simulated P(X = k) per stat, for the chart shape;
  the displayed "% to hit" stays the blended v_edges.model_p_*.
  M7 shadow rows also get distributions from 2026-11-08 (user go; same simulator + seed, run_id `~m7`, never read by
  the live views) so the ~11/20 M7 verdict compares edges/CLV under M8 as well as MAE.
  The history cache is re-read in full when the server returns a column the cache lacks (starter, added for M6).
- overnight (~5 AM ET): ingest box scores (target date + 2-day catch-up + open DQ retries) through the
  quality gate, recompute team context, grade every stored projection version -> `grades`.
- early (from 3 AM ET, right after overnight succeeds; `sql/019`): the morning run, earlier, so the slate has projections
  before 10 AM. Display only: Today / Edges show it until morning lands; tracked flags (Edge Results, CLV) stay morning /
  pre-tip (007 `flag_pairs`). Supabase dispatches daily.yml (`ops.daily_tick`, sql/022: every 15 min, at most every 30 min
  per run) until each run is `ok`: early 3:20-6:50, morning 9:50-11:50, pretip 17:05-18:35 ET (GitHub cron skipped the
  morning on 2026-10-27).
- morning (~10 AM ET) and pretip (~5:30 PM ET): ESPN rosters (current team), official injury report
  (last report <= as-of; ESPN roster flags only for teams the report doesn't cover), spread/total
  snapshot (timestamped), projections -> `projections` (one row per run_id × game × player; every
  version kept). Pretip skips games that already tipped. Placeholder P(play) table until Milestone 5
  for players ON the report; players not on it get the appearance share (`nbaprops/availability.py`):
  share of his last 10 ACTIVE (box-listed) games he appeared in, 82-game carryover across seasons,
  draft-bucket prior with no history (`reports/m3_stopgaps.md`). The user asked for "team's last 10
  games"; that version counts injured games as misses and lost on 2022-23, so active games are used.
  Team minutes are NOT scaled to 240 (tested at the user's request; worse minutes MAE everywhere).
  Nor "28+ fixed, others scaled to 240" (scaling up hurts). Down-only variant is ON (user approved 2026-10-18)
  (`projector.BENCH_SCALE_DOWN`): teams over 240 keep 28+ min players fixed, others scaled down.
  The Actions summary shows players with expected minutes (P(play) × MIN) >= 10.
- Supabase dispatches every live run (sql/022); GitHub cron is a backup only, 6 a day at :17 UTC (8, 11, 15, 16, 22, 23;
  each slot in the same ET window in EDT and EST; was hourly). GitHub cron is often 1-4 h late or skipped (2026-10-17/18, 10-27);
  `--mode auto` runs every mode due on the ET clock and not yet `ok` for its date, overnight first
  (from 03:00), then early (until 09:44), morning (09:45-16:59) or pretip (from 17:00). Summary Markdown goes to the Actions
  run summary page.
- Replays (`--replay --date D --store local`) simulate the as-of time with knowable-then data (box
  listing as roster, official PDF <= as-of, ESPN closing line) and write only to `data/pipeline/`.
  `--include-started` = live sources on a slate that already tipped (run_kind `test`), for checks only.
- History cache (`NBAPROPS_HISTORY_CACHE`, actions/cache in daily.yml): player_games is re-read only for the last 14
  days; older rows come from the cache if its row count and dq_flag count match Supabase, else one full read (~50 MB
  of PostgREST egress per full read). Lines read `prop_lines_last` (`sql/017`) for each key's latest rows.
- Preseason games are ingested (season_type `preseason`) but never used as history.
- Live slate runs insert today's games into `games` as scheduled rows (no score/venue) so line snapshots
  satisfy the `game_lines` FK; overnight ingest overwrites them. History and team context use final games only.
- Overnight also writes the season-average baseline (`baseline_preds`, method `season_avg`: earlier games
  this season, last season's average before a player's first game) for the dashboard accuracy view.

## Edge rule v2 (`sql/042`, research `reports/model_fix_2026_11.md`, 2026-11-18)
- Old rule (v1, 0.4 sim + 0.6 that offer's no-vig, 5 pp): walk-forward 11/1-11/17 -1.4% EV vs the close (sim leans under
  ~3.5 pp: the 2026-06 recal map + sim shape; and is over-weighted). v2 per offer: consensus fair P (all sportsbooks, moved
  to the line with the sim shape) + c x shrink x (centered sim gap) in logit; EV at the offer's price; not Pinnacle; 1 per
  player-game. Tiers: edge (0.75, EV >= 3%, ~12/day with frozen params, the board) and best play (0.6, EV >= 4%, ~5/day, a tagged subset).
  **Since 2026-11-18 (user) the record = EVERY flag (edge tier + best plays)**: Edge Results, landing, calendar, CLV, X Studio stats;
  best plays stay tagged (Edge Results / Edges / tracker filter); public top 10 ranks best plays first. Backtest: best +5.5% vs close (139 bets), edge +3.5% (359).
- Parameters in `edge_rule_config` / `edge_rule_centers` (service role only). live_from null = v1 everywhere, v2 columns
  computed alongside (edge_calc: v2_flag, v2_flag_best, v2_ev ...). Switch = UPDATE live_from, ONLY on the user's go
  (user 2026-11-18: first best plays only, then the full board the same day). Refit c / centers: research exp9.py.
- LIVE since 2026-11-18 (live_from 2026-11-08, public_from 2026-11-19: 11/8-11/18 = labelled backtest; sql/043 froze the
  posted daily top 10 before 11/19). Frozen-param backtest 11/8-11/17: full board 121 plays 65-49-7, +16.5u, +13.6% ROI, 75% beat the close
  (sportsbooks 78: +15.7u; PrizePicks 43: +0.8u); best plays 46, 22-21-3, -0.2u, +4.2% EV vs close. The 11/18 Kit email
  (sent) cites the best-play numbers.
  refresh_dashboard_store over the API times out (8 s) on big dates: run full refreshes in the SQL editor.
- DFS CLV (`sql/044` + 015, 2026-11-18, user: "was our -119 worth it at the close?"): PrizePicks picks on v2 dates get
  price_clv = closing sportsbook consensus moved to OUR line with the sim shape (v2 fair) minus the -119 break-even 54.34%
  (clv_basis 'consensus'; 11/8-17: 81% beat vs 66% line-only, +5.2% EV vs close), else PrizePicks' own line move, else PrizePicks'
  goblin/demon on our line (alt `variant` = the OVER side's type; over demon = toward the under; price_clv +-0.001,
  'pp_variant'). The alt trim keeps PrizePicks' last pre-tip alt rows in `prop_alt_pp_last`. Tracker: live consensus move.

## Dashboard data layer (`sql/003_dashboard_views.sql`, `docs/DASHBOARD_SCHEMA.md`)
- Lovable reads read-only views: `v_projections_latest`, `v_projection_versions`,
  `v_results`, `v_daily_accuracy`, `v_games`, `v_pipeline_health` (+ the edge/CLV views below). Signed-in users only
  (authenticated; the frontend's `supabase/auth-setup.sql`, admin-only pages via security_invoker + RLS). Raw
  tables keep RLS with no policies and all anon/authenticated grants revoked. Views run as owner (intended).
- Signed-out (anon) = public pages only (`sql/016_public_pages.sql`): `v_public_summary` (landing box: last night / last 7
  days / season, once per prop, CLV beat), `v_public_edge_results` (graded picks only, never today's pending picks),
  `v_clv_daily` / `v_clv_by_market` / `v_clv_by_book`. Periods start no earlier than 2026-11-08 (Monte Carlo live; user 2026-11-11;
  the site's Edge Results defaults there too, with a note on the old model's +2.6% / 5,942 props). 016 also revokes anon from every other view: re-run it after 007,
  013, 014, 015 or auth-setup.sql (new views get anon by Supabase's default privileges).
- Changing a view: edit 003 (it drops and recreates), keep `tests/test_dashboard_views.py` passing (DuckDB,
  `requirements-dev.txt`), update `docs/DASHBOARD_SCHEMA.md`.
- Edge views (`sql/007_edge_views.sql`, after 008 from phase2): `v_edges`, `v_line_movement`, `v_edge_flags`, `v_clv`,
  `v_edge_results`, `v_edge_summary`, `v_edge_thresholds` (building blocks `edge_pairs` / `edge_calc` not
  granted). Flags use only lines fetched <= projection time; closing = last is_closing snapshot. Tests:
  `tests/test_edge_views.py` (DuckDB). Anon access check: `python -m scripts.check_anon`.
- `prop_edges_grouped` (`sql/012`, on v_edges): one row per player+game+market+side, best real-book offer, `book_count`,
  `offers` JSON. 007 drops it: re-run 012 after re-running 007. Since 2026-11-10 offers carry `ev` (expected return per
  unit at that price, same math for every book incl. PrizePicks at -119) and `break_even` (shown for reference); offers and the main row rank by edge strength (edge_ratio),
  then ev (user 2026-11-10: show the best line).
  Re-run 012 -> 014 -> 032 after editing 012.
- CLV page (`sql/013`): `v_clv_props` (once per prop, best offer; median consensus fallback), `v_clv_offers` (per book),
  `v_clv_daily` / `v_clv_by_market` / `v_clv_by_book`; closing only after tip, preseason excluded, DFS line CLV only. Re-run 013 after 007.
- Stored results (`sql/014_dashboard_store.sql`): v_edges, prop_edges_grouped, v_edge_flags, v_line_movement, v_edge_summary
  and the five v_clv_* views select from `store_*` tables (same names/columns; the computing views are `*_live`).
  `refresh_dashboard_store()` recomputes per game (game_id filter): lines.py calls it for today after every run; pg_cron
  `nbaprops-dashboard-tick` (5 min: after a pipeline/lines run or a tip) and `nbaprops-dashboard-overnight` (08:15 UTC).
  Dates refreshed > 1 h after their last tip are final. Re-run order after a view change: 007, 010, 012, 013, 014, 015, 016, 027, 032 (032 restores the
  signed-in grants that recreating the views drops; without it the site gets "permission denied").
- Edge Results once per prop (`sql/015`, `v_edge_results_props`, authenticated only): scope `best` (best flag-time offer per
  prop and version) or a book; `is_final` = morning only (user 2026-10-28: the record is graded at the morning line and price, the number bettors can
  take when we post it; pre-tip-only props don't count; was pre-tip when present). 007 drops it.
  `scripts.check_anon` checks anon = public pages only, and fails a public view slower than 1.5 s.

- Public daily props pages (`sql/027`, 2026-11-02): `v_public_daily_props` (materialized, pg_cron every 15 min) = each
  date's 10 strongest MORNING edges (scope best + is_final, one per player, real sportsbooks, strength 1-4x, P(play)
  >= 0.9, not low confidence, no preseason), anon-readable incl. today's (the user approved showing 10 a day); results
  fill in after grading. `v_public_prop_days` = per-date record (archive + sitemap). `ops.indexnow_tick` pings IndexNow
  once per ET day from 10:30 (key e6ec6dfe85067d7449f869b6d258a2a8, served by the site at /<key>.txt). Frontend pages
  /props and /props/<date> (Lovable). Re-run 027 after 015 or 016 (they drop v_edge_results_props).
- Accounts (`sql/018`): `profiles` (display_name, referral_source, referral_other; filled by a trigger on auth.users from
  signUp options.data; users read their own row and may update only display_name, admins read all), `v_referral_counts`
  (security_invoker), `v_last_updated` (per date: projections_at, lines_checked_at, edges_refreshed_at). Authenticated only.
- UTM sign-up tags (`sql/071`, 2026-11-29, user): the site keeps the first tagged visit 30 days (frontend `src/lib/utm.ts`) and sends it
  with signUp -> profiles.utm_source / utm_medium / utm_campaign / utm_landing; `v_utm_counts` (admins). Tag ONLY links from outside the
  site (Kit emails: utm_source=kit&utm_medium=email&utm_campaign=<email file>, docs/email/README.md; social bios; r/PropPredictor sidebar),
  never links between our own pages (canonical tags keep tagged URLs out of search either way).
- Founding-member waitlist (`sql/045`, 2026-11-18, user; paid plans ~mid-December 2026 (user 2026-11-24: before costs hit in the 3rd week of each month; was ~January), pricing report "PropPredictor Pricing Strategy"):
  `founding_waitlist` (private, RLS, no grants), `join_founding_waitlist(p_email, p_source)` (anon + authenticated; signed in
  = account email) and `on_founding_waitlist()` (authenticated). Landing email form + one-click card on /today. Service role
  reads the list for the launch email; never print the emails. Confirm drive (2026-12-01, user): the 51 unconfirmed accounts (Kit tag `founding_confirm_2026_12`, draft 27399280) were promised founding-member status if they confirm by Sun 12/6 ET; `scripts.kit_waitlist` adds those who did to founding_waitlist.
- Player profile (`sql/020`): functions `player_info(p_player_key)` and `player_game_log(p_player_key, p_since)` (box score +
  our last pre-tip projection + the game's middle sportsbook line per market), security definer, authenticated only (checked
  by `scripts.check_anon`). Per-player calls, so no view scans every player.

## Marketing content (`scripts/content.py`, `nbaprops/content/`, `.github/workflows/content.yml`, `sql/021`)
- **The POTD is OFF since 2026-11-01** (user, after a 1-5 start: "I just want the POTD gone", for the foreseeable
  future): `scripts/content.py` POTD_ON = False (no POTD pick, card, posts or record; the weekly card drops it). The
  agent still runs and writes the props, parlay and X write-ups (AGENT_ON = True); docs/CONTENT_AGENT.md says no POTD.
- **Reddit BREAK since 2026-12-22 (user 2026-12-21: losing streak)**: `scripts/content.py` REDDIT_ON = False -> no r/sportsbook
  posts are stored (props, parlay, weekly, NCAAB comment); the replies routine skips Reddit (docs/CONTENT_REPLIES.md). Rules,
  picks, grading, X / Threads / IG and the r/PropPredictor bot are unchanged. 12/21 NBA props are in NOT_POSTED; the break
  (`REDDIT_PAUSES`) stays out of the posted record. Resume: REDDIT_ON = True, close the REDDIT_PAUSES range, drop the doc line.
- Daily posts for Reddit / X (no Instagram since 2026-10-30, user): POTD card, one card per highlighted prop, an alt-line
  parlay card, the morning cheat sheet, a weekly recap on Mondays (no daily results card since 2026-10-30), "cashed" recaps
  (1080x1350 PNG, headless Chrome) and captions per platform. Read-only on model data; writes only `content_*` tables
  and the private Storage bucket `content` (admins read; images and posts deleted after 30 days, picks kept).
- Flow (ET), dispatched by `ops.content_tick` (pg_cron every 15 min, Vault PAT): results 08:15 (grades content picks,
  + cleanup), shortlist 10:00 once the morning run is ok (else 10:30; sql/035, 2026-11-11), morning agent (inline in
  content.yml right after the shortlist; backup routine at 10:20 / 11:20 / 12:20 ET) reads it via
  `content_agent_shortlist` and submits via `content_agent_submit` (Vault token `content_agent_token`, never the service
  key), picks within 15 min of the agent's selection (rules fallback after 11:55). Picks are recorded in `content_picks` before tip and
  never overwritten: the posted POTD record is the graded table, not a hand count.
- Red flags (`nbaprops/content/picks.py`): P(play) < 0.9, injury report, low confidence, < 3 books, edge > 4x (news the
  model hasn't seen), minutes gap (any direction 20%, or 8% in the pick's direction), recent form or this season against
  the pick, a rotation teammate out (unders: no teammate redistribution until M7). Thresholds are screens, not model
  parameters. No headshots (photo rights); no distribution curves until M8 is live.
- Post text: the agent may send `copy` (its own Reddit / X / Instagram text: what stands out, line shopping from
  `offers`, today's news). `captions.apply_copy` uses it only if it passes `check_copy` (X <= 280, no links on Reddit,
  no "lock" / "guarantee" style words) and adds the POTD and props record lines; anything else keeps the template.
  AI-isms: `nbaprops/content/slop.py` (patterns from a Reddit reader's call-out, 2026-10-31); the agent runs
  `python3 -m nbaprops.content.slop <drafts>` until clean, `apply_copy` logs hits, `finalize` strips em dashes.
  `captions.finalize` runs on every stored post: no 21+ / "not betting advice" text, no ** bold on Reddit (user, 2026-10-26;
  the card images keep the 21+ footer). The daily props Reddit post always opens with "**Record: W-L, +X.XXu, +Y.Y% ROI**" (units + ROI added 2026-11-26, user), a blank line, then last night with its record and
  units in bold and ✅/❌ (user's posted format 2026-11-14; pick header with its write-up on the next line; bold numbers in the footer; counts from 2026-11-08, the Monte Carlo switch, since 2026-11-11: `scripts/content.py` RECORD_FROM),
  and ends (after the last prop) with the whole model's record paragraph from v_public_summary 'season' (`captions.props_footer`, user 2026-11-12), replacing any record line the agent wrote.
- Marketing leans (2026-11-19, user: ~4 v2 flags a day left 1 post): the shortlist also gets `tier` 'lean' candidates =
  the v2 rule's next-best plays (rule_ev >= `picks.LEAN_EV_MIN` 1%, one per player, unflagged players only), ranked below
  every flag; the agent fills to 4-5 props with them. Posts only: site, board and public record unchanged (the posted
  props record in the Reddit post does include them). Rollback: LEAN_EV_MIN = 1.0.
- Short-priced posted picks (2026-11-23, user: losing days kill engagement): `picks.short_price` = sportsbook price -110..-200;
  the shortlist ranks them first by model_prob and the agent picks them first (doc section 3). Clean shortlists 11/8-11/22:
  69.6% hit, +19% ROI, 12 of 14 winning days vs 52% / -4% in the old order. Posts only; every posted pick is still recorded
  and graded. Rollback: SHORT_MAX = -10000.
- Alt-line parlay (`nbaprops/content/parlay.py`, replaced the model-overs card 2026-10-30): 3-4 over candidates, each
  bumped down a sportsbook milestone rung (>= 1 below the main line and our projection, cleared in >= 80% of his last 10,
  leg -150 to -600), ONE book (DK / FD / BetMGM / Fanatics), different games, total -115 to +150; built at shortlist time
  (`content_shortlists.alt_parlay`, sql/025, shown to the agent) and rebuilt at picks; the agent's `copy.parlay.reddit`
  is used only if the legs match. Reddit (Parlay of the Day thread, info block in Unicode bold: ** showed literally when pasted, 2026-11-01;
  no ** anywhere in that post) + X. Legs recorded as
  kind `parlay` (over the rung); record counts from 2026-10-30 (parlay = loss if any leg loses). "Cashed" recap on a win.
- Results task (08:15, `ops.content_tick`, sql/026: one dispatch a day + one retry if it stored nothing): grading,
  cheat sheet, cashed X recaps of the slate's winners, Mondays the weekly recap (Reddit + X).
  Weekly card without the POTD (2026-11-02, user): every morning edge last 7 days, beat-the-close % (v_public_summary
  clv_beat), season record; no highlighted-picks block.
- Content page "posted" checkboxes: `content_posts.posted_at`, set by `content_mark_posted` (admins, sql/026);
  `store_posts` carries it over when a slot is rebuilt.
- Mondays the results task also builds the weekly recap (Mon-Sun POTD tiles, week + all-time POTD record, all flagged
  edges last 7 days); `--weekly` forces it.
- X reboot (2026-10-28, `nbaprops/content/xposts.py`, `sql/023`): every post has a suggested ET time (`post_at`).
  Results job (no extra Actions run) also builds the morning **cheat sheet** (slot `sheet`, X + IG ~8:30: props that
  hit in >= 80% of the last 10 games (>= 5 games, may span seasons), model on the same side; >= 70% if fewer
  than 5 players; lighter screen than POTD: P(play) >= 0.85, not on the injury report, >= 2 books, no 0.5 lines; user 2026-10-29) and `cashed_N` X
  recaps for the slate's winning POTD / props (reuse that day's card; the user quotes the original tweet). Picks: one X
  post per pick (`x_potd`, `x_prop_N`: Unicode-bold headline built by code, the agent's bullets or template bullets,
  rotating CTA + hashtags, fit to 280); POTD ~10:15 (was 11:00 until 2026-11-11), then ~45 min apart, all before first tip - 30 min.
  Wording rotates by date (`xposts.choose`; no repeats within a day). No list tweet / thread any more. Comment replies: deferred.
- **X Studio = 2 posts a day since 2026-12-14 (user: "i havent seen any x studio posts"; 1/day 12/12, weekly 12/9-12/11 after "slop")**: routine daily 10:15 ET writes a late-morning + an evening post, nothing reused; `buffer.STUDIO_PER_DAY` = 2 blocks extras (X + Threads). The X connector's own-timeline read went "Forbidden" ~12/10 and the routine silently posted nothing 12/10-12/14: the no-repeat history now comes from `agent_rpc history` (sql/081, content_posts), X is optional. Cards redesigned 2026-12-14 (`studio_cards.py`: editorial, sentence-case titles, optional `kicker`; old layout = cards.studio_card_v1). Every other day the finding comes from a free-account tool (sign-up hook).
- X Studio rework (`sql/068`, 2026-11-28, user: "havent seen any change in content for x studio"): content_agent_stats timed out for anon every morning (~25 scans of v_edge_results_props), so the agent only posted top-5 projection lists (0 likes in 9). Stats now cached daily from 08:30 ET (pg_cron `nbaprops-content-stats` -> `ops.content_stats_cache`), plus `nba_daily`, `ncaab_top25`, `ncaab_movers_7d`; new card types `bars` / `line` (`cards.bars_html` / `line_svg`); the doc makes the agent read our own last-7-days engagement first, post 2-3 a day, mix NBA + college, retire projection lists.
- No daily X question post since 2026-11-11 (user: 0 engagement). X Studio (`sql/034`, `docs/CONTENT_XSTUDIO.md`): claude.ai
  routine ~10:15 AM ET (X connector, no Actions minutes) studies what performs for prop / model tool accounts and writes
  1-4 original posts from our real numbers (`content_agent_stats`), each with a suggested time and a `media` note (what
  to attach / link in reply, stored in `title`); `content_agent_submit_xposts` checks them -> content_posts slot `studio`.
- Afternoon replies (`sql/029`, `docs/CONTENT_REPLIES.md`, 2026-11-06, user): claude.ai routine ~2 PM ET (no Actions
  minutes; social connector) drafts replies to X prop posts and r/sportsbook "NBA Props Daily" comments, ONLY where our model
  agrees (`content_reply_verdict`: latest live projection before now, game not started, projection past THEIR line on
  their side by >= v_edge_thresholds.proj_edge_min, P(play) >= 0.9, not low confidence, not Q/D/Out). Max 4 per platform
  per day, no links / hype words / **, re-checked server-side by `content_agent_submit_replies` -> `content_replies`
  (admins read; `content_mark_reply_posted`). The user posts them by hand from the Content page.
  Never our own accounts (X @PropPredictorAI, Reddit u/No-pressure-1044): rejected server-side by `sql/030`.
  Plus up to 3 X replies a day to trending sports-betting discussion posts (1,000+ views, no prop check; `sql/038`,
  `agent_rpc talk`, doc section 6, user 2026-11-14): content_replies rows with market 'discussion', player_key '-'.
- **Buffer (X only, `sql/039`, `nbaprops/content/buffer.py`, 2026-11-15, user)**: every X post (sheet, cashed, weekly, picks,
  parlay, X Studio) becomes a Buffer **draft** with its caption, card and suggested time (tags Picks / Results / Studio);
  the user approved them in Buffer until 11/16. **Auto mode from 2026-11-17 (user's go)**: `buffer.AUTO_FROM` = posts dated
  then on are SCHEDULED and publish without review (rollback: `AUTO_FROM = None`); scheduled-limit hit -> saved as draft +
  run fails (email); a tweet X rejects (status error) also fails the run.
  Pushed at the end of the results and picks runs, and by content.yml task `buffer` (ops.content_tick: X Studio posts
  waiting, max 3 a day; sql/040: on the first 15-min tick after the picks run, or from 12:00). Dedupe = content_posts.buffer_id (created once; edited while draft/scheduled; a post deleted in
  Buffer is never recreated; a rebuild that drops a post removes its open Buffer draft). Status / tweet link synced back
  (one list request per run; free plan: 10 scheduled per channel, ~1,000 requests per channel per 30 days). Cards are
  copied to the PUBLIC bucket `content-x` (random names; Buffer has no upload API) and deleted after 30 days. "Cashed"
  recaps (max 2 a day, biggest wins) quote the original tweet once Buffer has sent it, else post with the card. X Studio
  posts get a code-rendered card from the agent's `card` spec (`cards.studio_card`; default = season numbers). Key
  BUFFER_API_KEY (.env + GitHub secret; never print). Reddit unchanged (Content page).
  Every request is checked against a snapshot of Buffer's input schema first (`buffer.check_input`; a live test compares
  the snapshot with Buffer's schema); any post that misses Buffer fails content.yml's last step (GitHub email) and is
  retried by the next picks / buffer run (2026-11-16: channelId was missing and all 4 morning posts failed silently).
- **Threads + Instagram via Buffer (2026-11-16, user: automate straight away, no drafts; `nbaprops/content/social.py`, `sql/041`)**:
  content_posts rows with platform `threads` = a copy of every X post (one topic tag instead of the hashtag line; cashed =
  card post, no quote), and `instagram` (lighter, research-based: carousels > single images): `ig_picks` ONE carousel per
  slate (cover list + pick cards + parlay + season card, slides in `card.slides`/`card.urls`, caption "link in bio",
  5 hashtags), Mondays `ig_weekly` (weekly + season card), Stories `ig_story` (cheat sheet) and `ig_story_cashed_N`. Stories are 9:16 (1080x1920, `cards.story_frame`: the 4:5 card centered; 4:5 got zoomed/cropped on phones, user 2026-11-17).
  **Since 2026-11-18 (user: feed carousels did badly) `ig_picks` is a REEL** (`nbaprops/content/reel.py`): the same slides
  (hook cover "N NBA props our model likes tonight", pick cards, parlay, season) as 9:16 frames (story_frame) -> MP4 slideshow
  via ffmpeg (runner's binary, else imageio-ffmpeg; content.yml step), Buffer type `reel` + shouldShareToFeed, cover = frame 0
  (`card.video` / `card.thumb`, public copies `card.video_url` / `thumb_url`; `content-x` takes MP4 since sql/046). Any failure
  -> the carousel. Music: ROYALTY-FREE tracks only (never commercial songs: infringement, IG mutes them on business
  accounts), one per day rotating by date from Storage `content/music/` (local: data/music/); none = silent track.
  `buffer.CHANNELS` maps platform -> channel; same AUTO_FROM. Buffer IG type is `post` (several images = carousel;
  `carousel` is refused). The Content page still shows Reddit + X only. A Facebook group channel is connected but locked.
- **Instagram daily data Reels (2026-12-14, user: "actually entertaining" reels, 3+ a day; picks -> Stories)**: `nbaprops/content/reels_daily.py`
  renders Remotion templates (`video/src/DailyReels.tsx`, `video/render_daily.mjs`; content.yml sets up Node + `npm ci` in video/) ->
  `ig_reel_reveal` (results run, ~9:15: yesterday's posted props flip hit/miss, 3+ graded), `ig_reel_sim` (~11:30: a record edge's
  simulated outcomes vs the book line; the curve is TILTED so "N of 10,000" = the published model %, the raw sim is overconfident)
  and `ig_reel_quiz` (~2 PM: last 10 games vs the line, countdown, model side), biggest names first (projected points), tip 90+ min after
  the post. Safe area x 90-930, y 260-1360 (`render_daily.mjs --stills` draws Instagram's UI zones). Music: the user's 11 tracks in Storage
  `content/music/` (a different one per reel by date; the Christmas track Dec 1-26 only; Kevin MacLeod = CC BY credit line in the caption).
  The picks are Stories `ig_story_pick_N` (+ parlay); the old `ig_picks` slideshow Reel is retired. Any reel failure skips only that reel.
- **College basketball posts (2026-11-21, user; `nbaprops/content/ncaab.py`, sql/055 slot `ncaab`, sql/056 agent RPCs)**: the
  shortlist task stores the day's NCAAB value plays (v_ncaab_board) in `content_ncaab_shortlists` with automatic screens (line moved
  1.5+ pts against us since PropLine's first line, 20+ spreads, < 5 books, tip < 90 min); the morning agent (doc section 6) researches
  them on the web and submits 0-4 picks + copy (`content_agent_submit_ncaab`); content.yml step "College basketball posts" builds a
  logo card (ESPN CDN logos) for X / Threads / Instagram (Buffer) and the r/sportsbook NCAAB daily-thread comment (Content page,
  College Basketball section) from that selection, else the automatic picks. No college record/ROI in posts (paper only), except: every college Reddit comment opens with blank "Reddit ATS picks:" / "Model ATS picks:" lines the user fills in by hand (`ncaab.RECORD_HEADER`, user 2026-11-30).
  Hand-researched day: `python -m scripts.content ncaab --store supabase --picks-file F`.
  matchup_data (ncaab_game_detail) timed out for EVERY scheduled game ~12/15-12/19 (planner stats missing the newest
  ncaab_team_ratings as_of; finished games were fast): `sql/084` analyzes the college tables (autoanalyze every daily load
  + pg_cron `nbaprops-ncaab-analyze` 02:10 / 14:10 UTC). The night agent prompt requires a case from matchup_data (user 2026-12-20).
  **Night before since 2026-11-28 (user; sql/065, reports/ncaab_review_2026_11_27.md: 9 PM lines +2.0 pts CLV vs +0.6 at 10 AM)**:
  ops.ncaab_model_tick dispatches ncaab_model.yml ~21:00 ET for TOMORROW (daily = true: ESPN results first), then ~21:30 the
  paper rules `*_night` and content.yml task `ncaab-night` (shortlist -> night agent, NCAAB only -> posts; Reddit comment for
  the thread that opens ~9:30-10:20 PM ET, X / Threads / IG still next morning). Teams still playing tonight are screened /
  skipped. The morning predict re-runs after a night run. New paper rule `luck` (3P luck fade, from 12/1, 10 AM line) and
  `v_ncaab_paper_tiers` (core = home/neutral spread < 16, total6 = totals EV >= 6%, ml_open).
- Local: `python -m scripts.content shortlist|picks|results|buffer [--date D] [--picks-file F] [--weekly]` -> `data/content/<date>/`.
- **r/PropPredictor bot (2026-12-14, user; `docs/SUBREDDIT_BOT.md`, `sql/082`, `nbaprops/content/subreddit.py`, Devvit app `reddit-bot/`)**:
  - **How it posts:** Reddit's own API keys are closed, so a Devvit app installed on r/PropPredictor posts as u/proppredictorbot. Every 15 minutes it reads `sub_bot_queue` (SUBREDDIT_BOT_TOKEN, a Devvit secret; only its SHA-256 is in 082), uploads the graphics and submits rich-text posts.
  - **What Python builds:** content.yml's results / picks / ncaab runs build `sub_posts` (`scripts.content.sub_bot`, never blocks a run):
    - daily Daily Highlights (NBA props + alt parlay + college plays, stickied)
    - Mon college power rankings
    - Tue/Thu/Sat alt-line outliers (Parlay Pieces)
    - Wed/Fri minutes watch
    - Sat best college games
    - Sun discussion
  - **Content rules (user):**
    - NO records (no W-L / units / ROI of our picks; `subreddit.clean`)
    - write-ups + graphics
    - the r/sportsbook posts (content_posts, Content page) are unchanged; the user posts those by hand
  - **Preview:** `python -m scripts.subreddit preview --kind K`.
  - **Push since 2026-12-22 (sql/087):** Reddit refused both fetch domains, so pg_cron `nbaprops-sub-bot-push` sends due posts
    (images as data URLs, `sub_posts.images`) to the app's external endpoint (managed token; Vault `devvit_app_token` +
    `devvit_bot_url`). Waits on Reddit granting external-endpoints access (user's form); setup in docs/SUBREDDIT_BOT.md.
  - **Bundle mode LIVE since 2026-12-25 (user):** content.yml results / shortlist / picks / buffer / ncaab-night runs bake the due posts into reddit-bot/src/queue.json
    (`python -m scripts.subreddit bundle`) and `devvit upload` + `install` (secret DEVVIT_AUTH_TOKEN = ~/.devvit/token); the app's
    15-min scheduler posts each once (Redis). Rows stay 'queued'; links in `npx devvit logs PropPredictor`.

## Frontend (separate repo; hosted on Cloudflare Workers since 2026-11-09, Lovable being retired)
- `jbl2027/hardwood-projection-keeper`, cloned at `C:\Users\lasal\Projects\hardwood-projection-keeper` (readable via
  `.claude/settings.local.json` additionalDirectories). TanStack Start (SSR, nitro cloudflare preset; no code changes
  were needed to move). Cloudflare Worker `jbl2027-hardwood-projection-keeper` builds from GitHub (`npm run build`,
  deploy `npx wrangler deploy`; non-main branches get preview URLs); custom domains theproppredictor.com + www (www ->
  apex 302 in the app). DNS on Cloudflare (nameservers wanda / wells); IONOS mail MX, Brevo / Resend / Mailchimp DKIM and
  DMARC copied, DNS only. Supabase Auth Site URL = https://theproppredictor.com.
- The user retired Lovable (2026-11-09): Claude makes UI changes directly. Workflow: `git pull`, work on a branch,
  `npm test` + `npm run build` (Node is installed), push the branch -> Cloudflare preview URL for the user, merge to
  `main` ONLY on the user's "ship it"; never push to main without that OK. Don't commit package-lock.json (bun.lock is
  the lockfile) or a build-regenerated src/routeTree.gen.ts unless routes changed.

## Prop line collection (`nbaprops/lines.py`, `scripts/lines.py`, `.github/workflows/lines.yml`, `sql/004`)
- Collection only (no edges, not used by the model). Separate workflow: never touches daily.yml or its tables.
- PropLine API (`X-API-Key` header, key `PROPLINE_API_KEY`; never print it). Free tier 1,000 requests/UTC day,
  every request counts (events list too). Our hard cap: 700 per UTC day in `prop_api_usage` (PropLine's own
  `x-daily-used` header is respected as well). One request per open game per run (8 markets x 8 books: DraftKings, FanDuel, BetMGM, Pinnacle, Fanatics,
  BetRivers, Hard Rock, PrizePicks, Fliff; Fliff added 2026-11-24 (user) as a SHOWN offer only (sql/059: never in the consensus, never flagged, not in the alt 3PM paper rules or content leans, until its prices are reviewed); BetRivers + Hard Rock added 2026-11-08 (best price on ~1 in 3 props, ~+1% payout); Fanatics added and Underdog dropped 2026-10-29; Novig tried 10-29/30, dropped and its rows deleted (user:
  jumpy exchange prices); extra books cost no quota, only DB space).
- Dispatched by Supabase (`sql/011_lines_scheduler.sql`, docs/LINES_SCHEDULER.md): pg_cron every 5 min runs
  `ops.lines_tick()`, which calls GitHub's workflow-dispatch API via pg_net (PAT in Vault `github_lines_pat`) at the :07
  slots (hourly since sql/024, 2026-10-28, to save Actions minutes; was :07/:37; plus :27 / :47 from 10:00-14:00 ET since sql/058, 2026-11-23, user: tools too stale) and 8-13 min before each tip (ESPN scoreboard via pg_net), 7 AM - 11 PM ET (10 AM before 2026-10-24). GitHub cron skipped most runs on
  2026-10-19/20. lines.yml cron is a safety net only: 3 runs a day (15/19/23 UTC, Oct-Jun). Games come from ESPN (free); PropLine NBA events carry no ESPN id, so they are matched
  on NBA team ids + tip within 3 h (`prop_events`; events list at most every 2 h, only if a game is unmapped).
- Stored: main lines only (Underdog: payout_multiplier 1.0 on every side; `lines.real_main`: no side beyond +/-2000 for any
  book); a (game, book, market, player) row
  only when line/prices/suspension changed since its last stored row; a game's final-30-min snapshot stores
  every line (`is_closing`; `prop_closing_lines` = last one, `prop_closing_gap` = how close to tip). Players:
  PropLine `nba:<id>` -> crosswalk; else live ESPN roster name match -> `e:<espn id>`; else player_key null
  (`prop_players` + `prop_runs.unmapped`).
- Alt lines (`prop_alt_lines`, sql/025, from 2026-10-30): sportsbook milestones ("10+ Assists" stored as over 9.5) and
  alternate over/under lines (PrizePicks goblin/demon in `variant`), same request, change-only even at closing
  (`is_closing` marks rows fetched then), not read by dashboard views. Used by the alt parlay. ~60 MB/day, so the weekly
  prune also archives their price-only, non-closing ticks after 14 days (`lines.prune_alt`, archive/prop_alt_lines_archive/,
  one game per query; 2026-11-08). Since 2026-11-13 (`sql/037`, user: they were ~900 MB of 1.3 GB) only 3PM alt lines are
  kept: pg_cron `nbaprops-alt-lines-trim` (09:30 UTC) deletes every other market's alt lines once the game date is > 1 day old
  (today's parlay still reads the current ladders).
- `change_kind` per row (sql/005): opening | line | suspension | price | unchanged. Weekly prune (lines.yml
  `prune` job, Mondays 12:17 UTC): for ISO weeks whose games are all > 90 days old (14 before Supabase Pro, 2026-10-29), price-only ticks
  (`change_kind = price`, not closing) -> zstd Parquet `archive/prop_lines_archive/<week>.parquet` in Supabase
  Storage (merged with an existing file), re-downloaded and verified, THEN deleted; logged in `prop_prunes`.
  Never deletes opening rows, line moves, suspension flips, closing rows or unclassified (null) rows.

## Phase 2 status (branch phase2; see docs/PHASE2_NOTES.md)
- Every Phase 2 change sits behind a flag in `nbaprops/flags.py` (env, read at import); every default = main's
  behaviour. Merge check: `python -m scripts.flag_parity` (replays 3 dates, all flags off, phase2 vs main's code:
  identical projections; also the `flag-parity` job in `model_check.yml`). Flags: `NBAPROPS_TUNED_KH=on` (M4),
  `NBAPROPS_PPLAY=m5` (M5 hours-aware P(play), `nbaprops/pplay.py`), `NBAPROPS_MINUTES_MODEL=lgbm` (M6),
  `NBAPROPS_RATES_SHADOW=on` (M7 shadow rows: run_kind `shadow`, run_id `~m7`, never on the dashboard),
  `NBAPROPS_SIM=on` (M8 distributions -> `projection_dists`, sql/008), `NBAPROPS_VENUE=on` (venue on scheduled
  games rows), `NBAPROPS_REPLAY_FIDELITY=on` (replay fixes), `NBAPROPS_MONITOR=on` (M9 nightly loop, sql/009).
  model_version gains `+kh-m4`, `+pplay-m5`, `+min-m6-<version>` when those are on.
- Artifacts: `scripts/train_minutes.py`, `scripts/train_rates.py` (home PC) -> Storage bucket `models`.
- M9 (`nbaprops/monitor.py`, after overnight grading): dist_grades (PIT / CRPS), monitor_daily (additive sums by
  segment), model_alerts (spec 8.5 drift + watch list + retrain/audit reminders), sim_recal (live recalibration
  window), challenger_status (M7 shadow scored nightly; promotion is never automatic; season-start freeze 14 days,
  `reference/learning_loop.json`). Home PC: `scripts.monthly_retrain` (M6), `scripts.feature_audit` (quarterly),
  `scripts.feature_registry` (`reference/feature_registry.json`, spec 8.3 acceptance); reminders:
  `scripts/install_reminders.ps1` (Windows tasks) + nightly retrain_due / audit_due alerts.
- Shadow vs champion: `python -m scripts.shadow_report` (spec 8.4 rules, MAE until live CRPS).

## Intraday edge alerts (ntfy; `nbaprops/alerts.py`, `sql/072`, 2026-12-05, user)
- Phase 0 backtest `reports/intraday_alerts_phase0.md` (replay of the live v2 rule at every stored pull 11/8-12/4). Phase 1 (10-min
  Supabase polling) on hold: alerts run at the end of every existing lines run (scripts/lines.py, after the store refresh).
- Frozen rule: sportsbook prop+side that is a v2 flag now but not a 10 AM record flag, first appearance, tip 30+ min away, EV >= 8%
  (or EV 5-8% still flagged at the next lines run). PrizePicks: 5-pick Flex by the site optimizer rule with a new (non-morning) leg,
  4+ legs different from the morning slip and earlier alerts (user), max 3/day. Everything logged in `edge_alerts` for grading.
  Plus a morning summary once a day (user 2026-12-05): the 10 AM record's sportsbook picks (best offer per prop; edge_alerts
  kind 'sb' key 'morning-summary', skip it when grading) and the morning optimizer 5-pick Flex if its EV > 0.
  NTFY_TOPIC (.env + GitHub secret) unset = off. Personal alerts only; not on the site or in posts.

## Fast odds pulls + Parlay Pieces (`sql/073`, 2026-12-08, user; Phase 1 of the intraday alerts plan)
- pg_cron `nbaprops-fast-lines` (every minute) -> `ops.fast_tick()`: from 10:00 ET until each tip, PropLine event odds per open game
  via pg_net (no Actions minutes), spaced by budget (10 min when it fits; wider on big slates). Shared PropLine cap 700 -> 950 / UTC day
  (lines.py DAILY_CAP, ops.ncaab_tick); the poller spends only what's left after a reserve for the hourly runs, pre-tip runs and college.
- Parsed in SQL into `fast_lines` / `fast_alt_lines` = CURRENT state per game (each pull replaces the game's rows); wiped with
  `parlay_pieces_store` from 05:00 ET once the slate is over. prop_lines / prop_alt_lines / the hourly job unchanged (037 trim too).
- Alerts on every fast pull (`ops.fast_alerts`, sportsbooks only, same frozen rule as alerts.py; edge_alerts payload src 'fast'; pending
  confirmed at the game's next fast pull via ops.fast_alert_pending). Needs Vault secret `ntfy_topic`. PrizePicks slips + morning summary
  stay in the hourly Python job.
- Parlay Pieces (Sharp tool, `/tools?tool=pieces`, frontend `ParlayPieces.tsx`; replaced the Alt 3PM Ladder and the tracker's Alt 3PM tab,
  user): every sportsbook alt rung (all 8 stats; not PrizePicks / Fliff / Pinnacle) at the Fair Odds Calculator's probability (v2 edge
  tier), +EV rows in `parlay_pieces_store` (recomputed after each fast pull, hourly pull or projection run). `parlay_pieces()` = Sharp
  all, else top 2 (-1000..+300). Paper log `parlay_pieces_plays` (~10:30 ET, EV >= 5%, -1000..+300, 2+ books, one per player+stat+side,
  closing price next morning; `v_parlay_pieces_plays`, service role). Not on the site. Rule 2 (`sql/083`, 2026-12-16,
  user): `one_per_player` flag = the top-EV play per player per game among 3+ books (a player's stat overs move together;
  12/10-15 base -1.7% ROI, rule 2 +5.0% on 146, no EV threshold helped, CLV beat rises with EV). Review ~early January. alt3pm_ladder (053) stays for the Boost Calculator.
- Tail fix (`sql/074` + `sql/075`, 2026-12-10, user): the consensus moves to an alt line by the LOGIT gap (no-vig vs sim at the main
  line), clip 0.2%..99.8% (was the probability gap + 2%..98%: a player the books see playing more got ~30% at 4x his main line, 1,033 pieces
  over +100% EV). Same in Parlay Pieces, My Bets (ops.bet_nba_fair) and the Fair Odds Calculator (`fairOverAtLine`). The record's math
  (sql/042 edge_calc, 044 DFS CLV, the tracker's fairAtLine) is unchanged. The site pages through parlay_pieces() (1,000-row API cap).

## Novig exchange collection + bot (`sql/085`, `nbaprops/novig.py`, `docs/NOVIG_BOT.md`, 2026-12-21, user)
- Every lines.yml run reads Novig's PUBLIC catalog (no key, no PropLine quota): today's NBA props, 8 markets x plain/`_PROTECTED`
  -> `novig_markets` + change-only `novig_quotes`; sides at 0.20-0.85 priced with `public.novig_fair` (= ops.bet_nba_fair, the
  My Bets fair at any strike) after Novig's taker fee (c x P x (1-P), c = market.fee.preGame, 0.03) -> `novig_evals` (EV >= 0).
  Separate from everything: never in prop_lines / consensus / flags / record / posts / site.
- Bot (`novig_bot_config`): env `shadow` (default) = picks under the guardrails on the REAL book, simulated IOC fill from its
  depth, nothing sent; `paper` = also IOC orders on Novig's play-money exchange (secrets NOVIG_KEY_ID / NOVIG_PRIVATE_KEY);
  `production` = real money ONLY on the user's go (also needs env NOVIG_ALLOW_PRODUCTION=yes + production keys). Guardrails:
  quarter Kelly capped 1%/bet, 5%/day, 2%/game, 15% open, EV >= 4.5% after fee (v2 p) and >= 0 (market fair), skip if fair beats
  the ask by > 8 pp, 3+ books, ask 0.30-0.75, P(play) >= 0.9 / not low confidence / not on the report, regular + protected markets (086),
  15+ min before tip. Graded by `novig_bot_grade()`; `v_novig_bot`. Review ~early January.
- `sql/086` (user 2026-12-21): pg_cron `nbaprops-novig-fast` scans today's props every 5 min (10:00 ET to the last tip,
  pg_net) against the fair stored by the hourly run (<= 90 min old); the bot is ONE SQL function `novig_bot_decide` (shadow fill =
  top of book; paper/production = 'pending', sent by the Python run). One bet per PLAYER per day, max 40 bets/day, 4 players/game, 20% daily risk (shadow sizing; user: volume), regular + protected markets.
  Nightly `ops.novig_cleanup` (09:40 UTC) trims evals/quotes/markets. User is in CT (Novig ordered out of CT, Sept 2026): real
  money only from an allowed state (NY / TX trips), never a VPN.

## POTD paper run (`sql/079`, from 2026-12-12, user; POTD back on Reddit after the new year)
- One pick a day per strategy, price -200 or better, logged once (`potd_paper`, pg_cron `nbaprops-potd-paper` -> `ops.potd_paper_tick`),
  graded by `v_potd_paper` (service role). `night5` = night-before college spread (`model_night`) with EV >= 5% (~21:30 ET, written the
  night before; the POTD thread opens ~7 PM), else 10 AM: top-EV NBA record edge at a sportsbook -200..-110, else top 10 AM college
  spread; `night3u20` = night step EV >= 3% and spread < 20; `morning` = no night step. Rows before 12/13 = backfill. College 10 AM EVs
  run hot (spreads +3.6% EV vs +0.2% ROI) so NBA is never ranked against college by EV. Pick the strategy ~early January (user).

## Alt 3PM paper tracking (`sql/036`, from 2026-11-11, user)
- Backtest `scripts/alt3pm_backtest.py` -> `reports/alt3pm_backtest.md` (10/30-11/10: EV >= 5% best-book plays +15.4% ROI).
  Live paper tracking, no Actions minutes: pg_cron `nbaprops-alt3pm` -> `ops.alt3pm_tick()` logs once 10:30-13:00 ET (after
  the morning run) every sportsbook 3PM alt rung with morning-run Monte Carlo EV >= 5% (P(play) >= 0.9, not low confidence,
  best book per player + rung) into `alt_3pm_plays`; from 03:00 ET stores yesterday's last pre-tip price (CLV) before the
  alt prune archives ticks. `v_alt_3pm_plays` grades (service role only). Not on the site or in posts. Check-in ~2026-12-02.
- Second rule `r1` (`sql/047`, 2026-11-19, user; `reports/alt3pm_strategy_2026_11.md`): best book per player + rung (2+ books), fair = morning main-line 3PM consensus no-vig carried to the rung by a logit shift of the sim curve, EV >= 0, price <= +600 (`ops.alt3pm_r1_offers` = dry run). Column `rule` ('sim' | 'r1'). The sim rule lost -27% 11/11-11/17: the sim adds nothing beyond the main line.

## Member Tools (`sql/053`, shipped 2026-11-20, user; groundwork for the paid Sharp / Pro tiers ~mid-December)
- Site nav Tools dropdown -> `/tools` (Fair Odds Calculator) and `/tools?tool=alt3pm` (Alt 3PM Ladder), all signed-in members.
  Calculator = v2 edge-tier probability at any line, client side (`src/lib/tools.ts`: v_player_dists pmf + v_edges main lines +
  `v_edge_rule_params`), plus an odds converter. Ladder = `alt3pm_ladder()` (R1 math, every rung now, is_value = R1 rule).
  Tracker toggle NBA props | Alt 3PM (`alt3pm_tracked(date)` = logged R1 plays). All three blocked for anon (check_anon).
  2026-11-20 (user): /tracker opened to ALL members (paid feature later; nav right after Today): strategy cards with drop times
  (NBA ~10 AM, alt 3PM ~10:30 ET), live record since Nov 19 (v_edge_results_props; alt = `alt3pm_record()` sql/054), pick cards.
  The Player page moved under Tools as "NBA Player Research" (route still /player).
  PrizePicks Optimizer (2026-11-20, branch pp-optimizer; `reports/parlays_promos_2026_11.md`): legs = PrizePicks props with v2 p >= 55%
  (backtest 11/8-11/19: 172 legs hit 60.5% vs 54.25% break-even), 5/6-pick Flex, never 2/3-pick; payouts editable (shipped 2026-11-20).
  Boost Calculator (2026-11-21, branch boost-calc; frontend `src/lib/boost.ts`): profit boost EV with max bet / max boost winnings / max payout /
  min legs / min odds; leg chances = v_edges v2 model_p (every sportsbook prop) or typed odds with the book's prop hold removed; same-game
  pairwise correlation from research corr.py; break-even boost; quarter-Kelly stake.
  Tool launch week (2026-11-21, user; paid plans ~mid-December): Kit drafts docs/email/2026-11-2*_tool_*.html (11/22 fair odds, 11/23 player
  research, 11/24 PrizePicks, 11/25 boost, 11/27 alt 3PM; no Thanksgiving email); r/PropPredictor walkthroughs `scripts/launch_week.py`
  -> content_posts slot 'launch' (sql/057, Content page "Launch Week"). X / Threads / IG wait for launch videos (no Buffer yet).
  Public SEO pages (branch tools-seo): /nba-betting-tools hub + /nba-betting-tools/<slug> (src/lib/toolPages.ts: no-vig-calculator,
  prizepicks-calculator, profit-boost-calculator, alt-3pm-ladder, nba-player-research); free pure-math calculators (odds converter,
  PrizePicks EV, boost EV) work signed out, member tools stay behind the account; slugs listed in sitemap.xml from TOOL_PAGES.

## CBB tools (`sql/076`, frontend branch `cbb-tools`, 2026-12-10, user)
- Tools nav = double dropdown Tools -> NBA | CBB -> that sport's tools; /tools page has an NBA | CBB toggle. CBB: Rankings & Scouting Reports
  (`?tool=rankings`, `v_ncaab_rankings_m` = power rankings + conference + 7-day move, members), team profiles `/ncaab/team/<espn id>`
  (`ncaab_team_profile(p_team_id)`: ratings + ranks, trend, four factors with D-I percentiles, record / conf / ATS / splits / vs top 50-100,
  full schedule, conference table; scouting text built client side from the percentiles; no model lines or records of ours), the March Madness
  simulator (Sharp) and conference tourney sim placeholders (`?tool=conf&conf=big10|big12|sec|acc|bigeast`). Power Rankings left the NCAAB board
  (public /college-basketball keeps its top 10). Conference names: ESPN conference_id map in the frontend's college.functions.ts.

## March Madness Bracket Simulator (2026-11-28, user; frontend branch `bracket-sim`, merged into `billing` as Sharp only)
- Tools -> Bracket Simulator (`/tools?tool=bracket`, `src/lib/bracket.ts`, `BracketSimulator.tsx`): 64-team bracket, members pick teams per
  seed line for now (official field to auto-load after Selection Sunday: not built yet), win chance = Phi(ratings margin / 11.03) from
  v_public_ncaab_ratings (mu = mean of adj_o / adj_d, mu_p = mean tempo), exact round odds, max-expected-points bracket, upset watch; conference
  tournaments 'coming soon'. SEO page `/march-madness-bracket-simulator`. Marketing = the 2026 backtest only (user): 84th pct vs 69th most
  popular / 68th higher seed (`scripts/ncaab_bracket_backtest.py`, `reports/ncaab_bracket_backtest.md`; 6-year avg ~74 = about chalk).

## Paid plans + paywall (`sql/061`, `scripts/stripe_setup.py`, frontend branch `billing`; 2026-11-26, user)
- Tiers (user): **Free** = today's top 2 NBA edges (= the public /props top 2) + 1 NCAAB value play (top 10 AM paper play), the
  top PrizePicks Optimizer leg, Player Research, full graded record / CLV / archive, matchup pages without "Our call". **Pro**
  $19.99/mo, $199/yr = every edge (NBA + NCAAB), tracker, Fair Odds Calculator. **Sharp** $39.99/mo, $399/yr = Pro + full
  PrizePicks Optimizer, Alt 3PM Ladder, Boost Calculator. 7-day trial (card required, one per card fingerprint / account; $1 at sign-up since 2026-12-13).
- **Free-account hook (2026-12-12, user: sign-ups fell to ~2/day after launch)**: the Fair Odds Calculator is FREE for every signed-in
  member (`sql/078` `player_lines_today(p_player_key)`: one player's sportsbook main lines today, no model columns; v_edges stays gated),
  with Player Research and Rankings & Scouting Reports. Site: "Free" chips in the Tools menu, `FreeHook` section on the landing page /
  tools hub / sign-up form, "Create free account" is the landing hero's main button again (plans second). Boost Calculator alt legs =
  every alt line, all 8 stats, both sides (Parlay Pieces rows via parlay_pieces(), -400..-120, EV >= 0 at the book; was alt 3PM only).
- Stripe (TEST mode until launch): `scripts/stripe_setup.py` (idempotent; `--live`; `--webhook URL` writes STRIPE_WEBHOOK_SECRET
  to .env). Products pp_pro / pp_sharp, prices by lookup_key, codes FOUNDING50 (waitlist, 50% forever), MEMBER25 (members, 25%
  x 3 months), an owner test code; all expire 2026-12-31. Billing portal config metadata app=proppredictor.
- Failed renewals (`sql/080`, 2026-12-13, user): past_due = FREE tier until paid (was full access while Stripe retried; the first 3 trial
  renewals all declined). **$1 paid trial from 2026-12-13 (user)**: checkout adds the one-time price `trial_fee` (product pp_trial,
  stripe_setup) to the first invoice, charged at sign-up so empty cards fail up front; trials started before that stay as they were.
- ONE switch: `billing_settings.paywall_on` (false). Off = nothing changes for anyone except `paywall_testers` (the admins),
  who get the paid site to test. `paywall_tier()` = free | pro | sharp for signed-in member requests only (SQL editor, cron,
  service role, token RPCs = sharp). Enforced in the DB: v_edges / prop_edges_grouped redefined in place (re-run 061 after 014),
  v_edge_results_m, v_ncaab_board_m, v_public_props (today top 2 once live, else 10), ncaab_game_page, alt3pm_*_m,
  locked_preview (market / side / EV / books of hidden edges, never the player). 015 and 027 drop 061's views first: re-run 061 after them.
- Site server (Cloudflare secrets STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, BILLING_TOKEN; never the service key): checkout +
  portal server functions, `/api/stripe-webhook` -> `billing_save` / `billing_get` (BILLING_TOKEN; only its SHA-256 is in 061).
- Launch day (user's go only): `sql/062_paywall_launch.sql` (switch on + revokes the old ungated names; rollback inside), live
  key + `stripe_setup --live` + live webhook, drop noindex on /pricing, move v_public_daily_props to BLOCKED in check_anon.

## My Bets: members' own bet + CLV tracker (`sql/063`, frontend branch `bet-tracker`; 2026-11-27, user)
- Tracker dropdown PropPredictor Model | My Bets (`/tracker?view=mine`). One site-wide bet slip (`BetSlip.tsx`): "+ Track" on Edges
  rows / offers, the college board and matchup pages; logging from the tracker uses tonight's games / players / v_edges lines. Every
  field is editable (line / odds / side / book; `edited` flag). Step 2 (`sql/064`, branch bets-step2): parlay builder ("Add to parlay",
  floating Parlay button, legs editable, book's parlay price + boost; EV/CLV = legs' fair P with boost.ts's same-game correlation),
  Track from the Boost Calculator and PrizePicks Optimizer (kind 'dfs': payout table stored, graded by hits; voids drop a size),
  profit chart. pg_cron now runs ops.user_bets_tick2().
- Tables `user_bets` + `user_bet_legs` (RLS: own rows only; writes only via log_bet / update_bet / delete_bet / settle_bet).
  The server prices every leg: NBA fair at ANY line = sql/042's v2 fair (sportsbook consensus moved to the line with the player's
  sim distribution, push removed); NCAAB = no-vig per book -> market margin / total on a normal curve (ncaab_rule_config sd), read
  at the bettor's number. ev_market / ev_model at log; clv = EV vs the closing fair at the bettor's line and price (one %: line +
  price moves). Logged after tip = late, no CLV. pg_cron `nbaprops-user-bets` (15 min) = `ops.user_bets_tick()`: CLV after tip,
  NBA grading from player_games (DNP = void), NCAAB from ncaab_games finals; sport 'other' = manual.
- log_bet requires paywall_tier() = 'sharp' (everyone before launch, Sharp after); reading your own history never does.

## NCAAM game lines (data only, 2026-11-05; model planned ~late Nov) (`sql/028`, `nbaprops/ncaab/`, `scripts/ncaab.py`)
- Separate from everything NBA. Goal: model moneylines, spreads and totals for men's college basketball later.
- Live lines with **no Actions minutes**: pg_cron `nbaprops-ncaab-lines` (5 min) runs `ops.ncaab_tick()`, which calls
  PropLine's slate endpoint through pg_net (`/sports/basketball_ncaab/odds`, markets h2h/spreads/totals, 10 books incl.
  Pinnacle; ONE request = whole slate, ~9 MB) hourly at :12 around the clock (8 AM-midnight until 2026-11-10) and 8-13 min before each distinct tip,
  and parses the response in SQL on the next tick (`ops.ncaab_parse`): `ncaab_events` (PropLine event, names, tip),
  `ncaab_lines` change-only per (event, book, market; line = home spread / total; price_a = home / over), every line
  re-stored in the final 30 min (`is_closing`), `ncaab_lines_state` = current line. Counts in `prop_api_usage` (700 cap
  shared with NBA). Key in Vault `propline_api_key`. Junk guard: |price| <= 2000. Alternates not stored.
- Daily data job `python -m scripts.ncaab daily` (inside the first lines.yml run after 7 AM ET; `ncaab_runs`; a failure
  never fails the NBA run): ESPN D1 scoreboards (last 7 days + next 3) -> `ncaab_games` / `ncaab_teams` /
  `ncaab_lines_hist` (ESPN's DraftKings line with the opening number); team box scores -> `ncaab_team_games`; PropLine
  team names -> ESPN (`ncaab_team_xwalk`: normalized name, `ingest.ALIASES`, then game match; unmapped kept with null);
  `ncaab_events.game_id` (both teams + tip within 3 h, either home/away order: PropLine flips neutral-site games).
- **Model (from 2026-11-19, user's research `NCAAM Free Data Predictive Modeling.md`)**: plan + milestones in
  `docs/NCAAB_MODEL_PLAN.md`. M0 done (`nbaprops/ncaab/dataset.py` -> data/ncaab/games_model.parquet, `reports/ncaab_m0_data.md`):
  ESPN pickcenter's prediction sites (teamrankings, numberfire, accuscore, betegy) are NOT market lines, always excluded.
  M1 ratings (`nbaprops/ncaab/ratings.py`, `reference/ncaab_m1_params.json`, `reports/ncaab_m1_ratings.md`); M2 features
  (`features.py`, `roster.py` + `scripts/ncaab_players.py` player boxes, `venues.py` + GeoNames -> `reference/ncaab_venues.csv`)
  + LightGBM residuals (`scripts/ncaab_m2.py`, `reports/ncaab_m2.md`). M3 rule at the open (`scripts/ncaab_m3.py`, `_ml.py`,
  `reports/ncaab_m3.md`): 2025-26 spreads 56.6% / totals 56.5%; live this season totals ok, spreads not; no moneyline edge.
  ESPN's daily `open_spread` is NOT a true opener from 2026-27 (equals close 47%): use PropLine snapshots for openers.
  **M4 paper tracking (2026-11-19, user go; `sql/048`)**: frozen artifacts (`scripts/ncaab_m4_artifacts.py` -> reference/
  ncaab_prior_2026.json, ncaab_lgb_*.txt, ncaab_rules.json), `nbaprops/ncaab/predict.py` = `python -m scripts.ncaab predict`
  in `ncaab_model.yml` (dispatched by ops.ncaab_tick 08:00-09:45 ET) -> ncaab_predictions; 10:05 ET ops.ncaab_paper_log ->
  ncaab_paper_bets (10 AM PropLine median line / best ML price, rules in ncaab_rule_config), Pinnacle close next morning,
  `v_ncaab_paper` grades. Parity: live predictor == backtest (totals exact, margins <= 0.4 pts: home venue from past games only).
  Review after 2-3 weeks on the user's go. sql/052 (2026-11-20): the model / paper tick is `ops.ncaab_model_tick` (048 had
  named it ops.ncaab_tick, an overload of 028's line tick: both crons failed "not unique" from 11/19 ~2:20 PM ET; never reuse
  a function name for an overload that a cron calls with no args). sql/049: opener paper log (rules `*_open`, predictions include last night's
  late results: slightly flatters it), `ncaab_team_ratings` (predict writes daily). Site (shipped 2026-11-19, user):
  members' board = Edges -> NCAAB (`?sport=ncaab`, `v_ncaab_board` sql/050, authenticated only): model vs market spread /
  total + Value (same rule as the paper log, on the CURRENT median line; strong >= 8% EV), defaults to value plays;
  public `/college-basketball` = SEO + top-10 PropPredictor Power Rankings (`v_public_ncaab_ratings` anon); game lines
  are NOT public. Logos: ESPN CDN a.espncdn.com/i/teamlogos/ncaa/500/<team_id>.png. Public college record = ATS spreads only (sql/066
  `v_public_ncaab_results`, 2026-11-28, user; frontend branch ncaab-record: NBA props | NCAAB spreads dropdown on /edge-results and
  /clv): every model spread flag from 11/21, the night flag when there is one else 10 AM, at the best line when flagged, graded
  games only, CLV vs Pinnacle close. Tracker tab "CBB ATS" (`/tracker?model=ncaab`) = sql/067 `ncaab_tracked(date)`
  (incl. pending; Pro after launch, the billing branch gates it). Still no college record/ROI in POSTS.
- History (home PC, resumable cache `data/raw/ncaab/lines/<season>.jsonl`): `python -m scripts.ncaab backfill
  --seasons 2019-2027`: sportsdataverse ESPN schedules + team box scores (back to 2003 available) and ESPN pregame lines
  per game (summary pickcenter to 2022, core odds from 2023 with opening numbers; "Live" providers skipped; untimestamped,
  mostly closing -> same known-leak caveat as NBA history). PropLine history starts 2026-11-01 only. TheRundown free key
  (THERUNDOWN_API_KEY) = backup source only (3 books, 5-min delay, no history on free).

## Architecture
- Python for all data/modeling (`nbaprops/` package, `scripts/` entry points, `tests/`).
- Historical backfill runs ONCE locally on the home PC. Daily automation runs on GitHub Actions
  (scheduled) and writes to Supabase Postgres. A Lovable dashboard later reads Supabase (read-only).
- Secrets: `.env` locally (gitignored); GitHub Actions secrets `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`.
- Model artifacts → Supabase Storage, versioned; keep the last 3 champions for rollback.
- Supabase Pro since 2026-10-29 (8 GB database, 100 GB Storage; was free tier 500 MB): still store player-game rows and parsed features, not raw JSON. Raw pulls stay
  local under `data/raw/` (gitignored), versioned with fetch timestamps.
- GitHub cron is UTC and can be delayed: schedule with slack, make jobs idempotent, and store every
  projection version with timestamps.

## Data sources & constraints
- **stats.nba.com (nba_api): local backfill ONLY** (blocks cloud IPs). Rate limit ~1 req / 0.6 s with
  retries + backoff (`nbaprops/http.py`).
- **ESPN = primary daily source** (scoreboard/schedule, game-summary box scores, pickcenter
  spreads/totals, core athlete bios; `nbaprops/sources/espn.py`).
- **cdn.nba.com role: box-score fallback for the data quality gate ONLY, and only where it passes.**
  It needs the full browser header set in `nbaprops/http.py` (User-Agent and Referer required).
  Locally (home PC) it passes → used by the backfill gate. In the cloud it is probed once per run
  (`quality.cdn_available()`); on 403 it is disabled for that run and flagged games stay flagged.
  Confirmed 403 from GitHub Actions (daily pipeline dry run, 2026-10-17): in the daily pipeline it is
  effectively dropped (gate flags instead of fixing); only the local backfill uses it. Never re-enable it there
  (no code path depends on it). Never a primary source; never used for schedules or odds.
- **Official injury report PDFs** (2021-22+, ak-static.cms.nba.com, parsed with pdfplumber;
  `nbaprops/sources/injury_report.py`). Store PARSED rows with report timestamps, not PDFs. For backfill
  fetch only the slots needed (last report ≥ 30–60 min before each tip).
  - URL format: hourly `_HHAM.pdf` through 2025-12-21; 15-min `_HH_MMAM.pdf` from 2025-12-22.
    Missing slot = HTTP 403. Use the timestamp **inside** the PDF (an `_05PM` file is stamped 5:30 PM).
- ESPN historical pregame spread/total: summary `pickcenter`, then core `odds`; skip "Live" providers.
  See "Known leaks".
- Fallback historical source: sportsdataverse releases on GitHub (no NBA odds there).
- Static arena table: coordinates, time zone, altitude flag.

## Plan
**Phase 1 — launch by Oct 20 (season opener)**
0. Smoke test of every daily source from GitHub Actions (`.github/workflows/smoke_test.yml`,
   manual trigger; `python -m scripts.smoke_test`). Historical spreads + injury URL pattern checks.
1. Local backfill 2021-22 → 2025-26 (no injury PDFs yet): player logs (traditional, advanced, tracking —
   tracking/advanced are research-only per the parity rule),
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
- Backfill (resumable; rerun to retry failures): `python -m scripts.backfill_download --seasons S --stages espn,nba,bio[,tracking]`
  → `python -m scripts.build_crosswalk` → `python -m scripts.backfill_build --seasons S`
  → `python -m scripts.spot_check_bref --season S` → `python -m scripts.load_supabase --seasons S`
  → `python -m scripts.verify_load` (Supabase counts == local; DB size)
- Structural baseline + MAE report: `python -m scripts.run_baseline` → `reports/m2_structural_baseline.md`
- Schema: `sql/001_backfill_schema.sql`, `sql/002_daily_pipeline.sql`, `sql/003_dashboard_views.sql` (apply
  once each in the Supabase SQL editor; the service key can't run DDL)
- Dev deps for the view tests: `.venv/Scripts/python -m pip install -r requirements-dev.txt`
- Cold start backtest: `python -m scripts.backtest_cold_start` → `reports/m3_cold_start.md`
- Stopgaps backtest (appearance-share P(play), 240-minute scaling): `python -m scripts.backtest_stopgaps`
  → `reports/m3_stopgaps.md` (+ `appearance_prior` in `reference/structural_params.json`)
- Prop lines: `python -m scripts.lines [--store local] [--date D] [--prune]` (`sql/004`, `sql/005` first)
- Daily pipeline: `python -m scripts.daily --mode auto|overnight|early|morning|pretip[,..] [--date D] [--replay]
  [--include-started] [--store supabase|local]`
- Prefix Python commands with `PYTHONIOENCODING=utf-8` in Git Bash (player names break cp1252).
