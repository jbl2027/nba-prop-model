# Dashboard data layer (for the Lovable frontend)

Six read-only Postgres views in the Supabase `public` schema, created by `sql/003_dashboard_views.sql`.
The dashboard reads them with the **anon key** through Supabase's REST API (PostgREST), e.g.

```
GET {SUPABASE_URL}/rest/v1/v_projections_latest?game_date=eq.2026-10-20&order=exp_min.desc
    apikey: <anon key>   Authorization: Bearer <anon key>
```

or `supabase.from('v_projections_latest').select('*').eq('game_date', '2026-10-20')` with supabase-js.

Rules for the frontend:
- **Read-only.** anon can SELECT these six views and nothing else. Raw tables are not reachable.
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
- **Morning (~10 AM ET) and pre-tip (~5:30 PM ET):** write new projection versions.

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
| version | text | `morning` or `pre-tip` |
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

Every version per player-game: normally one `morning` and one `pre-tip` row. Use it to compare how a projection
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
| job | text | `overnight`, `morning`, `pre-tip` (in that order) |
| last_success_utc | timestamptz | when the last successful run finished |
| last_success_date | date | slate date that run covered (overnight: the game date ingested) |
| hours_since_success | numeric | hours since `last_success_utc` |
| model_version | text | model version of that run |
| last_run_utc | timestamptz | start of the most recent attempt (success or not) |
| last_run_status | text | `ok` or `failed` |
| open_dq_issues | bigint | open data-quality issues (box scores waiting for a retry/fix); same on every row |

A healthy day on a game day:
- overnight ran after 3 AM ET;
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
