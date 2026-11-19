# Dashboard data layer (for the Lovable frontend)

Six read-only Postgres views in the Supabase `public` schema, created by `sql/003_dashboard_views.sql`, plus seven
line / edge views from `sql/007_edge_views.sql` (see "Lines and edges" at the end).
The dashboard reads them with the **anon key** through Supabase's REST API (PostgREST), e.g.

```
GET {SUPABASE_URL}/rest/v1/v_projections_latest?game_date=eq.2026-10-20&order=exp_min.desc
    apikey: <anon key>   Authorization: Bearer <anon key>
```

or `supabase.from('v_projections_latest').select('*').eq('game_date', '2026-10-20')` with supabase-js.

Rules for the frontend:
- **Read-only.** Signed-in users (authenticated) read these views; admin-only pages via RLS (frontend
  `supabase/auth-setup.sql`). Signed-out visitors (anon) read only the public views of `sql/016` (see
  "Public pages" below). Raw tables are not reachable.
- **Never use the service key in the frontend.**
- Timestamps (`timestamptz`) come back as ISO-8601 in UTC. Convert to ET for display.
- `date` columns are ET calendar dates, the NBA's own game date.
- Numbers are already rounded for display (`numeric`). REST returns them as JSON numbers.
- PostgREST returns at most 1,000 rows per request, so page with `Range` / `.range()` or filter by date.
- Stat codes: `min` minutes, `pts` points, `reb` rebounds, `ast` assists, `fg3m` 3-pointers made (3PM),
  `stl` steals, `blk` blocks, `tov` turnovers, `pra` PTS+REB+AST, `pr` PTS+REB, `pa` PTS+AST, `ra` REB+AST.
- Projections are **conditional on playing**: the line for "if he plays". `p_play` is the probability he plays.
  `exp_min = p_play × min` is the expected minutes before knowing whether he plays.
- Only live production runs appear. Replays and tests never do.

The data refreshes on GitHub Actions, hourly, whenever a job is due:
- **Overnight (~3-9 AM ET):** ingests last night's box scores and grades them, which fills `v_results` and `v_daily_accuracy`.
- **Early (~3-6 AM ET, right after overnight), morning (~10 AM ET) and pre-tip (~5:30 PM ET):** write new projection
  versions. Early is shown until morning lands; edges are tracked (Edge Results, CLV) from morning and pre-tip only.

Sample rows below come from the 2025-26 opening-night replay (2025-10-21), run through the same view SQL.

---

## `v_projections_latest`

The latest projection version per player per game. This is the main "today's slate" table. Same columns as
`v_projection_versions`, restricted to `is_latest = true`.

| column | type | meaning |
|---|---|---|
| game_date | date | ET game date |
| game_id | text | ESPN game id (joins to `v_games.game_id`) |
| matchup | text | `AWAY @ HOME` |
| team | text | player's team (tricode, e.g. `OKC`) |
| opponent | text | opponent tricode |
| home_away | text | `home` or `away` (player's team) |
| tip_utc | timestamptz | scheduled tip-off |
| player_key | text | stable player id: NBA person id, or `e:<ESPN id>` for players not yet mapped |
| player_name | text | display name |
| position | text | position from the player bio (e.g. `G`, `F`, `C`, `PG`); falls back to G/F/C group |
| injury_status | text | official injury report status at projection time (`Out`, `Doubtful`, `Questionable`, `Probable`, `Available`), or ESPN roster flag; null = not listed |
| p_play | numeric | probability he plays (0-1). Listed on the report: status table (Out 0, Doubtful .08, Questionable .55, Probable .93, Available 1). Not listed: share of his last 10 active games he appeared in |
| confidence | text | `low` / `medium` / `normal`. low = rookie or < 10 career games, first 5 games with a new team, or within 3 games of returning from a 10+ game absence; medium = first 5 games of the season or new-team games 6-15 |
| exp_min | numeric | expected minutes = p_play × min |
| min, pts, reb, ast, fg3m, stl, blk, tov, pra, pr, pa, ra | numeric | projected stat if he plays |
| version | text | `early`, `morning` or `pre-tip` |
| created_at | timestamptz | when this version was made (information cutoff) |
| model_version | text | e.g. `structural-v1@0ec939c` |
| is_latest | boolean | always true here |

Sample:
```json
{"game_date": "2025-10-21", "game_id": "401809243", "matchup": "HOU @ OKC", "team": "OKC", "opponent": "HOU",
 "home_away": "home", "tip_utc": "2025-10-21T23:30:00+00:00", "player_key": "1628983",
 "player_name": "Shai Gilgeous-Alexander", "position": "G", "injury_status": null, "p_play": 0.988,
 "confidence": "medium", "exp_min": 33.6, "min": 34.0, "pts": 29.4, "reb": 4.9, "ast": 6.2, "fg3m": 1.72,
 "stl": 1.61, "blk": 0.92, "tov": 2.32, "pra": 40.6, "pr": 34.4, "pa": 35.6, "ra": 11.1, "version": "pre-tip",
 "created_at": "2025-10-21T21:30:00+00:00", "model_version": "structural-v1", "is_latest": true}
```

## `v_projection_versions`

Every version per player-game: normally one `early`, one `morning` and one `pre-tip` row. Use it to compare how a projection
moved after injury news. Columns are identical to `v_projections_latest`; `is_latest` is true only on the newest
row of each (game_id, player_key). Sort by `created_at`.

Sample (the earlier, morning row for the same player):
```json
{"game_date": "2025-10-21", "game_id": "401809243", "matchup": "HOU @ OKC", "team": "OKC", "player_key": "1628983",
 "player_name": "Shai Gilgeous-Alexander", "p_play": 0.988, "exp_min": 33.6, "pts": 29.4, "version": "morning",
 "created_at": "2025-10-21T14:00:00+00:00", "is_latest": false, "...": "same columns as above"}
```

## `v_results`

Graded player-games: the **last version made before tip** against the actual box score. One row per player
per game the model projected. Rows appear the morning after the game.

| column | type | meaning |
|---|---|---|
| game_date, game_id, matchup, team, opponent, home_away, player_key, player_name | as above | |
| version | text | version graded (`pre-tip` normally; `morning` if no pre-tip version was made before tip) |
| projected_at | timestamptz | when that version was made |
| p_play | numeric | P(play) in that version |
| confidence | text | confidence in that version |
| played | boolean | played at least 1 minute |
| dq_excluded | boolean | the team's box score failed the data quality check: not graded |
| graded | boolean | `played and not dq_excluded`: the row counts in accuracy |
| proj_<stat> | numeric | projection (conditional on playing) |
| act_<stat> | real | actual (null if he did not play) |
| err_<stat> | numeric | error = projection − actual (null unless graded). Positive = projected too high |

`<stat>` is each of min, pts, reb, ast, fg3m, stl, blk, tov, pra, pr, pa, ra.

Sample:
```json
{"game_date": "2025-10-21", "game_id": "401809243", "matchup": "HOU @ OKC", "team": "OKC", "opponent": "HOU",
 "home_away": "home", "player_key": "1628983", "player_name": "Shai Gilgeous-Alexander", "version": "pre-tip",
 "projected_at": "2025-10-21T21:30:00+00:00", "p_play": 0.988, "confidence": "medium", "played": true,
 "dq_excluded": false, "graded": true,
 "proj_min": 34.02, "act_min": 47, "err_min": -12.98, "proj_pts": 29.43, "act_pts": 35, "err_pts": -5.57,
 "proj_reb": 4.93, "act_reb": 5, "err_reb": -0.08, "proj_ast": 6.20, "act_ast": 5, "err_ast": 1.20,
 "proj_fg3m": 1.72, "act_fg3m": 1, "err_fg3m": 0.72, "proj_stl": 1.61, "act_stl": 2, "err_stl": -0.39,
 "proj_blk": 0.92, "act_blk": 2, "err_blk": -1.08, "proj_tov": 2.32, "act_tov": 3, "err_tov": -0.68,
 "proj_pra": 40.56, "act_pra": 45, "err_pra": -4.44, "proj_pr": 34.36, "act_pr": 40, "err_pr": -5.64,
 "proj_pa": 35.64, "act_pa": 40, "err_pa": -4.36, "proj_ra": 11.13, "act_ra": 10, "err_ra": 1.13}
```
(That game went to double overtime, hence 47 minutes.)

## `v_daily_accuracy`

Per game date and stat: model mean absolute error (MAE) against a **season-average baseline**, plus a rolling
7-day window (that date and the 6 days before it, weighted by player-games). Long format: 12 rows per date, one
per stat.

- **Baseline:** the player's average in his earlier games this season (regular season, play-in and playoffs). Before his first game of a season it uses last season's average.
- **Fair comparison:** `model_mae_compared` and `baseline_mae` use exactly the same player-games: those graded and having a baseline. Rookies with no history are excluded from that pair.
- **Model overall:** `model_mae` covers every graded player-game.

| column | type | meaning |
|---|---|---|
| game_date | date | ET game date |
| stat | text | `MIN`, `PTS`, `REB`, `AST`, `3PM`, `STL`, `BLK`, `TOV`, `PRA`, `P+R`, `P+A`, `R+A` |
| n_graded | bigint | player-games graded that date |
| model_mae | numeric | model MAE over all graded player-games |
| n_compared | bigint | graded player-games that also have a baseline |
| model_mae_compared | numeric | model MAE on the compared set |
| baseline_mae | numeric | season-average baseline MAE on the compared set |
| n_graded_7d | numeric | player-games graded in the 7-day window |
| model_mae_7d | numeric | rolling 7-day model MAE (all graded) |
| model_mae_compared_7d | numeric | rolling 7-day model MAE, compared set |
| baseline_mae_7d | numeric | rolling 7-day baseline MAE, compared set |

Lower is better. The model beats the baseline when `model_mae_compared < baseline_mae`.

Sample:
```json
{"game_date": "2025-10-21", "stat": "PTS", "n_graded": 39, "model_mae": 4.751, "n_compared": 37,
 "model_mae_compared": 4.877, "baseline_mae": 4.829, "n_graded_7d": 39, "model_mae_7d": 4.751,
 "model_mae_compared_7d": 4.877, "baseline_mae_7d": 4.829}
```

## `v_games`

The schedule with spread/total and the final score once it's in. It covers every game since 2021-22, plus today's
slate from the morning run onward.

| column | type | meaning |
|---|---|---|
| game_date | date | ET game date |
| game_id | text | ESPN game id |
| season | text | e.g. `2026-27` |
| season_type | text | `regular`, `playin`, `playoffs`, `preseason` |
| tip_utc | timestamptz | tip-off |
| away, home | text | tricodes |
| matchup | text | `AWAY @ HOME` |
| spread_home | real | home spread (negative = home favored), e.g. -6.5 |
| total | real | over/under total points |
| line_type | text | `pregame` (last snapshot at or before tip), `closing` (only a post-game closing line exists), or null (no line) |
| away_score, home_score | int | final score; null until final |
| n_ot | int | overtime periods |
| status | text | `final`, `scheduled`, or `awaiting result` (tipped, final not ingested yet) |

The spread and total are shown for context only; the model does not use them as targets.

Sample:
```json
{"game_date": "2025-10-21", "game_id": "401809243", "season": "2025-26", "season_type": "regular",
 "tip_utc": "2025-10-21T23:30:00+00:00", "away": "HOU", "home": "OKC", "matchup": "HOU @ OKC",
 "spread_home": -6.5, "total": 224.5, "line_type": "closing", "away_score": 124, "home_score": 125, "n_ot": 2,
 "status": "final"}
```

## `v_pipeline_health`

One row per job, for a status panel.

| column | type | meaning |
|---|---|---|
| job | text | `overnight`, `early`, `morning`, `pre-tip` (in that order) |
| last_success_utc | timestamptz | when the last successful run finished |
| last_success_date | date | slate date that run covered (overnight: the game date ingested) |
| hours_since_success | numeric | hours since `last_success_utc` |
| model_version | text | model version of that run |
| last_run_utc | timestamptz | start of the most recent attempt (success or not) |
| last_run_status | text | `ok` or `failed` |
| open_dq_issues | bigint | open data-quality issues (box scores waiting for a retry/fix); same on every row |

A healthy day on a game day:
- overnight ran after 3 AM ET;
- early ran after overnight, before 9:45 AM ET;
- morning ran after 9:45 AM ET;
- pre-tip ran after 5 PM ET;
- every `last_run_status` is `ok`.

A job whose `last_run_status` is `failed` retries on the next hourly run.

Sample:
```json
{"job": "overnight", "last_success_utc": "2026-10-18T17:39:50+00:00", "last_success_date": "2026-10-17",
 "hours_since_success": 2.1, "model_version": "structural-v1@4916df6", "last_run_utc": "2026-10-18T17:39:33+00:00",
 "last_run_status": "ok", "open_dq_issues": 0}
```

---

# Lines and edges (`sql/007_edge_views.sql`)

Seven more read-only views, also readable with the anon key. They compare the model with the prop lines the
line collector stores every 30 minutes. Books are `draftkings`, `fanduel`, `betmgm`, `pinnacle`, `prizepicks`
and `underdog`; only main lines are stored. Markets are `pts`, `reb`, `ast`, `fg3m`, `pra`, `pr`, `pa`, `ra`.

How to read them:
- **Prices** are American odds (`-110`). PrizePicks has no real prices (PropLine sends +100 placeholders): every
  PrizePicks pick is priced and graded at `PRIZEPICKS_FAIR_ODDS` = -119 (sql/007; 5-pick Flex break-even per leg),
  and its probability edge is model P minus that break-even (54.3%), not minus 50%.
- **No-vig implied probability:** each side's implied probability, divided by their sum, so over + under = 1.
  It needs both prices.
- **Model probabilities** (`model_p_over`, `model_p_under`, `model_p_push`) come from the simulated
  distribution (Milestone 8). They are conditional on playing, because a prop on a player who doesn't play is
  void. Until distributions are switched on, these columns are null and every edge is a projection edge.
- **`edge_type`:**
  - `probability`: model probability and two-sided prices both exist. The edge is model P(side) minus the
    no-vig P(side), and the model side is the side with the larger edge.
  - `projection`: otherwise. The edge is `projection - line`; positive means over.
- **Flag thresholds** (`v_edge_thresholds`): a probability edge of at least 5 points, or a projection edge of at
  least 0.25 of the stat's typical miss (PTS 1.5, REB 0.6, AST 0.4, 3PM 0.3, PRA 1.9, P+R 1.7, P+A 1.6, R+A
  0.8). `edge_ratio` is the edge divided by its threshold; 1 or more means flagged. `edge_bucket` is `1-1.5x`,
  `1.5-2x`, `2-3x` or `3x+`.
- **Point in time:** a flagged edge (`v_edge_flags`, `v_clv`, `v_edge_results`) uses only lines fetched at or
  before that projection was made. `v_edges` is the live board: the newest projection against each book's line
  right now.
- **Closing line:** the line in the game's last snapshot inside 30 minutes of tip. A line missing from that
  snapshot was pulled.
- **Price history:** price-only changes older than 90 days are moved to the archive each week; line moves, opening
  lines and closing lines are kept. For edges more than 2 weeks old, `flag_price` can be the earlier stored price of
  the same line, and `n_price_moves` counts only what is still stored.

## `v_edges`

Today's board (ET date): one row per player, market and book, using the latest projection version.

| column | type | meaning |
|---|---|---|
| game_date, game_id, tip_utc, matchup, team, opponent | | as in `v_projections_latest` |
| player_key, player_name | text | player |
| market | text | `pts` `reb` `ast` `fg3m` `pra` `pr` `pa` `ra` |
| stat | text | display label (`PTS`, `3PM`, `P+R`, ...) |
| book | text | sportsbook / DFS app |
| line | real | that book's current main line (the closing line once the closing snapshot exists) |
| over_price, under_price | int | American odds; null = side not offered; PrizePicks always -119 |
| suspended | boolean | market suspended at the book |
| line_fetched_at | timestamptz | when that line was last stored |
| line_is_closing | boolean | the line comes from the closing snapshot |
| no_vig_over, no_vig_under | numeric | no-vig implied probability of each side |
| projection | numeric | model projection of the stat if he plays |
| proj_minus_line | numeric | projection - line |
| model_side | text | `over` / `under` (null when projection = line on a projection edge) |
| model_p_over, model_p_under, model_p_push | numeric | model probability of each outcome at this exact line (push only on whole-number lines); null without a distribution |
| prob_edge | numeric | model P(side) - no-vig P(side); null for projection edges |
| edge_type | text | `probability` or `projection` |
| edge_ratio | numeric | edge / threshold |
| flagged | boolean | edge_ratio >= 1 and not suspended |
| best_line, best_price, best_book | | best offer for the model's side across all books: lowest line for an over, highest for an under, then the best price (non-suspended first) |
| confidence | text | `low` / `medium` / `normal` |
| p_play | numeric | probability he plays |
| injury_status | text | report status at projection time |
| projection_version | text | `early` / `morning` / `pre-tip` |
| projected_at | timestamptz | when the projection was made |
| model_version | text | model version |
| edge_rule | text | `v1` (0.4 sim + 0.6 no-vig, 5 pp) or `v2` (sql/042, game dates >= edge_rule_config.live_from) |
| best_play | bool | v2 only: a best play (shrink 0.6, EV >= 4%); flagged = edge tier (EV >= 3%) or best play |
| rule_ev | numeric | v2 only: expected return per unit of the side at this offer's price |

Sample (test data):
```json
{"game_date": "2026-10-19", "game_id": "g1", "tip_utc": "2026-10-20T09:20:57+00:00", "matchup": "PHI @ NYK",
 "team": "PHI", "opponent": "NYK", "player_key": "1", "player_name": "Tyrese Maxey", "market": "pts", "stat": "PTS",
 "book": "draftkings", "line": 21.5, "over_price": -120, "under_price": 100, "suspended": false,
 "line_fetched_at": "2026-10-20T01:20:57+00:00", "line_is_closing": false, "no_vig_over": 0.522, "no_vig_under": 0.478,
 "projection": 22.0, "proj_minus_line": 0.5, "model_side": "over", "model_p_over": 0.55, "model_p_under": 0.45,
 "model_p_push": 0.0, "prob_edge": 0.028, "edge_type": "probability", "edge_ratio": 0.57, "flagged": false,
 "best_line": 21.5, "best_price": -120, "best_book": "draftkings", "confidence": "medium", "p_play": 0.9,
 "injury_status": null, "projection_version": "pre-tip", "projected_at": "2026-10-20T02:20:57+00:00",
 "model_version": "structural-v1"}
```

## `v_line_movement`

One row per game, player, market and book: opening line against current or closing line.

| column | type | meaning |
|---|---|---|
| game_date, game_id, tip_utc | | game |
| player_key, player_name, market, stat, book | | as above |
| opening_line, opening_over_price, opening_under_price | | first stored line |
| opening_no_vig_over | numeric | no-vig P(over) at opening |
| opened_at | timestamptz | when the opening line was first stored |
| current_line, current_over_price, current_under_price | | last line before tip |
| current_no_vig_over | numeric | no-vig P(over) now / at close |
| current_at | timestamptz | when that line was stored |
| line_status | text | `current` (no closing snapshot yet), `closing`, or `pulled` (missing from the closing snapshot) |
| suspended_now | boolean | suspended in the latest row |
| line_change | real | current - opening (points) |
| n_line_moves | bigint | times the line changed |
| n_price_moves | bigint | times only the prices changed (same line) |
| last_line_move_at | timestamptz | time of the last line change |

Sample:
```json
{"game_date": "2026-01-09", "game_id": "g0", "tip_utc": "2026-01-10T00:30:00+00:00", "player_key": "1",
 "player_name": "Tyrese Maxey", "market": "pts", "stat": "PTS", "book": "draftkings", "opening_line": 24.5,
 "opening_over_price": -110, "opening_under_price": -110, "opening_no_vig_over": 0.5,
 "opened_at": "2026-01-09T14:00:00+00:00", "current_line": 26.5, "current_over_price": -110,
 "current_under_price": -110, "current_no_vig_over": 0.5, "current_at": "2026-01-10T00:10:00+00:00",
 "line_status": "closing", "suspended_now": false, "line_change": 2.0, "n_line_moves": 2, "n_price_moves": 0,
 "last_line_move_at": "2026-01-10T00:10:00+00:00"}
```

## `v_edge_flags`

Every flagged edge, at both the morning and pre-tip versions (the last of each before tip), with the line known
when that version was made and the closing line.

| column | type | meaning |
|---|---|---|
| game_date, game_id, tip_utc, matchup, player_key, player_name, market, stat, book | | as above |
| version | text | `morning` / `pre-tip` |
| run_id | text | projection run |
| flagged_at | timestamptz | projection time = decision time |
| line_fetched_at | timestamptz | when the flag-time line was stored (always <= flagged_at) |
| edge_type, model_side, edge_bucket, edge_ratio, prob_edge, projection, proj_minus_line | | as in `v_edges` |
| model_p_side | numeric | model probability of the flagged side |
| flag_line, flag_price, flag_no_vig, flag_decimal | | line, American price, no-vig P(side) and decimal odds at flag time |
| confidence, p_play, model_version | | |
| closing_line, closing_price, closing_no_vig | | same book's closing line, price and no-vig P(side); null if the line was pulled |

Sample:
```json
{"game_date": "2026-01-09", "game_id": "g0", "tip_utc": "2026-01-10T00:30:00+00:00", "matchup": "PHI @ NYK",
 "player_key": "1", "player_name": "Tyrese Maxey", "market": "pts", "stat": "PTS", "book": "draftkings",
 "version": "pre-tip", "run_id": "p0", "flagged_at": "2026-01-09T22:30:00+00:00",
 "line_fetched_at": "2026-01-09T18:00:00+00:00", "edge_type": "probability", "model_side": "over",
 "edge_bucket": "1.5-2x", "edge_ratio": 1.78, "prob_edge": 0.089, "projection": 27.0, "proj_minus_line": 1.5,
 "model_p_side": 0.6, "flag_line": 25.5, "flag_price": -115, "flag_no_vig": 0.511, "flag_decimal": 1.87,
 "confidence": "normal", "p_play": 0.95, "model_version": "structural-v1", "closing_line": 26.5,
 "closing_price": -110, "closing_no_vig": 0.5}
```

## `v_clv`

Closing line value for the edges flagged at the **morning** projection: did the market move toward the model?

| column | type | meaning |
|---|---|---|
| (flag columns) | | as in `v_edge_flags`, morning only |
| has_closing | boolean | a closing line exists for that book |
| same_line | boolean | closing line = flag-time line |
| line_clv | real | points moved toward the model's side (over: close - flag; under: flag - close) |
| price_clv | numeric | closing no-vig P(side) - flag-time no-vig P(side). Null without two-sided prices; when the line also moved it compares different lines (see `same_line`) |
| clv_direction | text | `toward model`, `away from model`, `no move` or `no closing line` (line first, then price) |

Sample:
```json
{"game_date": "2026-01-09", "book": "draftkings", "player_name": "Tyrese Maxey", "stat": "PTS",
 "flagged_at": "2026-01-09T15:00:00+00:00", "line_fetched_at": "2026-01-09T14:00:00+00:00", "edge_type": "projection",
 "model_side": "over", "edge_bucket": "1-1.5x", "edge_ratio": 1.0, "projection": 26.0, "flag_line": 24.5,
 "flag_price": -110, "flag_no_vig": 0.5, "closing_line": 26.5, "closing_price": -110, "closing_no_vig": 0.5,
 "has_closing": true, "same_line": false, "line_clv": 2.0, "price_clv": 0.0, "clv_direction": "toward model"}
```

## `v_edge_results`

Every flag (morning and pre-tip) graded against the box score.

| column | type | meaning |
|---|---|---|
| (flag columns) | | as in `v_edge_flags` |
| actual | real | the stat he recorded |
| result | text | `win` / `loss` / `push` at the flag-time line; `void` = he did not play; `no result` = box score failed the quality check; `pending` = not graded yet |
| profit | numeric | 1 unit flat at the flag-time price: win = decimal odds - 1, loss = -1, push / void = 0; null without a price |
| line_clv, price_clv | | as in `v_clv` |

Sample:
```json
{"game_date": "2026-01-09", "book": "draftkings", "player_name": "Tyrese Maxey", "stat": "PTS", "version": "morning",
 "flagged_at": "2026-01-09T15:00:00+00:00", "edge_type": "projection", "model_side": "over", "edge_bucket": "1-1.5x",
 "edge_ratio": 1.0, "projection": 26.0, "confidence": "normal", "p_play": 0.95, "flag_line": 24.5, "flag_price": -110,
 "closing_line": 26.5, "actual": 28.0, "result": "win", "profit": 0.909, "line_clv": 2.0, "price_clv": 0.0}
```

## `v_edge_results_props` (sql/015; Edge Results page, signed-in users)

Also on `v_edge_flags`, `v_edge_results` and here: `edge_rule`, `best_play`, `ev` (see `v_edges`). On v2 dates every flag counts
(user 2026-11-18): Edge Results, the landing record (v_public_summary), the CLV views and the public top 10 (best plays
ranked first); best_play marks the tagged subset. sql/044: PrizePicks / Underdog rows (v2 dates) also carry `clv_basis`
(line / consensus / pp_variant), `cons_flag_nv` (flag-time sportsbook consensus P(our side) at our line) and `cons_books`;
their line_clv / price_clv follow that basis (consensus: closing minus flag-time no-vig, paired books).

`v_edge_results` once per prop: it has one row per flag (every book x every version), so one pick at six books in
both versions counts up to 12 times. Same columns as `v_edge_results`, plus:

| column | type | meaning |
|---|---|---|
| scope | text | `best` = one row per prop (game + player + market) and version: the best offer at flag time (a real sportsbook before PrizePicks / Underdog, then the biggest edge, i.e. the best line for projection edges, then the better price); a book name = that book's own row |
| is_final | boolean | the version that counts: morning only (since 2026-10-28; graded at the morning line and price). Pre-tip-only props don't count; was pre-tip when present |
| book_count | bigint | books that flagged the prop in that version (`best` scope; 1 for a book scope) |

Edge Results reads: `scope=eq.best&is_final=is.true` (default), `scope=eq.<book>` for the book filter, and
`version=eq.<v>` instead of `is_final` for the version filter. Always filter by `game_date`.

## Public pages (sql/016; readable signed out)

Signed-out visitors (anon) can read `v_public_summary`, `v_public_edge_results` and the CLV aggregates `v_clv_daily`,
`v_clv_by_market`, `v_clv_by_book`, the daily props page views `v_public_daily_props` / `v_public_prop_days`
(sql/027), and nothing else.

`v_public_edge_results`: the columns of `v_edge_results_props` without `pending` rows. A pick shows up once its game is
graded (overnight run), so today's picks are never readable signed out. Same filters as Edge Results (`scope`, `is_final`,
`version`, `game_date`).

`v_public_summary`: one row per period, for the landing-page results box.

| column | meaning |
|---|---|
| period | `last_night` (latest graded date), `last_7_days` (the 7 dates ending there), `season` (since Aug 1 of that season) |
| sort | 1, 2, 3 (display order) |
| from_date, to_date | the period; to_date = latest graded game date |
| first_graded_date | first date in the period with graded picks (season: the first night of results) |
| picks, wins, losses, pushes | once per prop (scope `best`, `is_final`), as on Edge Results |
| hit_rate | wins / (wins + losses) |
| units | flat 1-unit profit |
| roi | units / priced picks |
| clv_props | props with a closing line (`v_clv_daily.with_closing`) |
| clv_beat | share of those whose line or price moved toward the model by close (`toward_model / with_closing`) |

Every period is returned whatever its sign: show losing weeks too.

## `v_last_updated` (sql/018; signed-in users)

One row per ET game date: `projections_at` (latest early / morning / pre-tip run that finished), `projections_version`
(`morning` | `pre-tip`), `lines_checked_at` (latest lines run that fetched PropLine), `edges_refreshed_at` (latest
recompute of the stored edges for that date). Any of them can be null (e.g. no lines run yet).

## `profiles` / `v_referral_counts` (sql/018; signed-in users)

`profiles`: user_id, display_name, referral_source (`reddit`, `x`, `instagram`, `facebook`, `google`, `ai_search`,
`friends_family`, `other`), referral_other, created_at, updated_at. Filled at sign-up from `supabase.auth.signUp`
`options.data`; a user reads only their own row and can update only `display_name`; admins read every row.
`v_referral_counts`: referral_source (`unknown` when not given), signups, first_signup, last_signup (admins see all).

## `v_edge_summary`

Graded flags (win / loss / push) summarised, one row per (dimension, level).

| column | type | meaning |
|---|---|---|
| dimension | text | `all`, `edge_bucket`, `market`, `book`, `confidence`, `version`, `edge_type` |
| level | text | the value (`all` for the overall row) |
| n, wins, losses, pushes | bigint | counts |
| hit_rate | numeric | wins / (wins + losses) |
| n_priced | bigint | bets with a price (PrizePicks at -119) |
| profit | numeric | units won, flat 1 unit |
| roi | numeric | profit / n_priced |
| avg_line_clv, avg_price_clv | numeric | average CLV |
| first_date, last_date | date | date range covered |

Sample:
```json
{"dimension": "all", "level": "all", "n": 6, "wins": 6, "losses": 0, "pushes": 0, "hit_rate": 1.0, "n_priced": 4,
 "profit": 3.68, "roi": 0.921, "avg_line_clv": 1.17, "avg_price_clv": 0.003, "first_date": "2026-01-09",
 "last_date": "2026-01-09"}
```

## `v_edge_thresholds`

The flag thresholds in force: `market`, `stat`, `proj_edge_min` (points) and `prob_edge_min` (probability).

Sample: `{"market": "pts", "stat": "PTS", "proj_edge_min": 1.5, "prob_edge_min": 0.05}`

### prop_edges_grouped (sql/012)

The Best Bets board with one row per player + game + market + side (`v_edges` has one row per book offer). Every
`v_edges` column, taken from the best offer for that side: a real sportsbook before PrizePicks / Underdog (their +100
prices are placeholders; a DFS-only prop still shows), not suspended first, then lowest line for OVER / highest for
UNDER, then the better price (-118 beats -121). Extra columns:

| column | type | meaning |
|---|---|---|
| book_count | int | offers for this prop (books listing it on this side) |
| offers | jsonb | every offer, strongest first: `{book, line, price, edge, edge_pct, strength, suspended}`; price = that side's American odds, edge = projection - line, edge_pct = edge / line x 100, strength = edge_ratio |

### CLV page (sql/013)

All flags are morning flags of live runs on regular / play-in / playoff games. A closing line is assigned only after
tip (last snapshot strictly before tip; `closing_source` = `closing` | `last_snapshot` | `consensus_fallback`).
PrizePicks / Underdog: line CLV only (`flag_no_vig`, `closing_no_vig`, `price_clv` null).

| view | grain | use |
|---|---|---|
| v_clv_props | one row per player + game + market + side (best flag-time offer, as prop_edges_grouped) | prop list, line-CLV histogram |
| v_clv_offers | one row per book offer | per-book drill-down |
| v_clv_daily | game_date | tiles + trend chart |
| v_clv_by_market | game_date x market | By Market table |
| v_clv_by_book | game_date x book (from offers) | By Book table |

v_clv_props columns: game_date, game_id, tip_utc, started, matchup, season_type, player_key, player_name, market, stat,
model_side, book, is_dfs, book_count, flagged_at, line_fetched_at, edge_type, edge_bucket, edge_ratio, prob_edge,
projection, confidence, p_play, flag_line, flag_price, flag_no_vig, closing_line, closing_price, closing_no_vig,
closing_source, closing_snapshot_utc, closing_minutes_before_tip, consensus_books, has_closing, same_line, line_clv,
price_clv, clv_direction ('toward model' | 'away from model' | 'no move' | 'no closing line'). v_clv_offers: the same
minus book_count / consensus_books. Fallback (`consensus_fallback`): the chosen book dropped its line before close, so
closing_line = median main closing line across sportsbooks (consensus_books of them); prices and price_clv null.

Aggregates: props (offers in v_clv_by_book), with_closing, toward_model, away_from_model, no_move, consensus_fallback
(not in by_book), line_clv_sum, line_clv_n, avg_line_clv, price_clv_sum, price_clv_n, avg_price_clv. For a date range,
filter game_date, sum the counts and compute averages as *_sum / *_n (PostgREST returns at most 1,000 rows per request).

### Stored results (sql/014)

`v_edges`, `prop_edges_grouped`, `v_edge_flags`, `v_line_movement`, `v_edge_summary` and the five `v_clv_*` views keep
their names and columns but read stored tables, so a read never recomputes from the line history. The stored rows are
refreshed per game:
- after every line collection run (today's games), and within 5 min of any pipeline run, line run or tip;
- overnight (4:15 AM EDT / 3:15 AM EST) for the final closing lines. Past dates are not recomputed once final.

So the board can lag a new projection version or line snapshot by up to 5 minutes. `started` on the CLV views is
computed at read time. Filter by `game_date` (all of these views are indexed on it).

## Player profile: `player_info` / `player_game_log` (sql/020; signed-in users, functions)

Called per player (`supabase.rpc("player_info", { p_player_key })`, `supabase.rpc("player_game_log", { p_player_key })`;
optional `p_since` date, default 450 days back = this season and last). Anon cannot call them.

- `player_info`: one row (none for an unknown key): player_key, player_name, nba_player_id, espn_player_id, team (latest
  roster), position, jersey, height_in, weight_lb, birthdate, age, draft_year, draft_round, draft_number, roster_date,
  last_game_date.
- `player_game_log`: one row per final game, newest first (preseason and data-quality-flagged games excluded; DNPs kept
  with `played = false`): game_date, game_id, season (`2026-27`), season_type, team, opponent, home_away, team_score,
  opp_score, result (W/L), starter, played, dnp_reason, min, pts, reb, ast, fg3m, stl, blk, tov, pra, pr, pa, ra, fgm,
  fga, fg3a, ftm, fta; `proj_*` + `proj_version` = our last projection before tip (null before 2026-10-20 or if not
  projected); `line_pts` ... `line_ra` = the game's line (each book's last line before tip, the middle sportsbook line,
  else PrizePicks / Underdog; null when none was collected).

Sample (`player_game_log('1628983')`, first row): `{"game_date": "2026-10-22", "season": "2026-27", "opponent": "DEN",
"home_away": "home", "result": "W", "played": true, "min": 35, "pts": 17, "reb": 2, "ast": 3, "pra": 22,
"proj_version": "pre-tip", "proj_pts": 28.0, "line_pts": 30.5, "line_reb": 3.5, "line_pra": 41.5}`

## Daily public props pages (sql/027; readable signed out)

`v_public_daily_props`: one row per pick, the 10 strongest morning edges of each game date (rules in sql/027). Today's
rows are readable signed out from the morning run on (about 10 AM ET); the result columns fill in after grading.

| column | meaning |
|---|---|
| game_date, rank | ET date; 1-10 by edge strength |
| game_id, tip_utc, matchup | the game |
| player_name, market, stat | e.g. `pts` / `PTS` |
| side | `over` or `under` (the model's side) |
| book, line, price | the best real-sportsbook offer at the morning call (what the pick is graded at) |
| projection, edge_ratio | our projection; strength (1 = the flag threshold) |
| flagged_at | when the morning call was made |
| result | `pending`, `win`, `loss`, `push` or `void` |
| actual, closing_line, line_clv, profit | after the game: final stat, last line before tip, line movement toward us, flat 1-unit profit |

`v_public_prop_days`: one row per date (`picks`, `wins`, `losses`, `pushes`, `pending`, `first_tip`, `published_at`)
for the /props archive and the sitemap. Filter both by `game_date`.
