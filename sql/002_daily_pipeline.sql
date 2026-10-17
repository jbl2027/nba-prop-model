-- Milestone 3 schema (daily pipeline). Run once in the Supabase SQL editor after 001. Idempotent.
-- Every projection version is kept (one row per run_id × game × player); runs are timestamped.

create table if not exists pipeline_runs (
  run_id        text primary key,           -- <target_date>_<mode>_<kind>_<run time UTC>
  run_kind      text not null,              -- live | replay
  mode          text not null,              -- overnight | morning | pretip
  target_date   date not null,              -- ET slate date (overnight: the date ingested/graded)
  asof_utc      timestamptz not null,       -- information cutoff (live: run time)
  started_utc   timestamptz not null,
  finished_utc  timestamptz,
  status        text not null,              -- ok | partial | failed | skipped
  model_version text,
  summary       jsonb                       -- counts, source status, MAE
);
create index if not exists pipeline_runs_date on pipeline_runs (target_date, mode);

create table if not exists rosters (
  snapshot_date  date not null,             -- ET date of the run
  team           text not null,
  espn_player_id text not null,
  nba_player_id  bigint,                    -- via the crosswalk; null for players not yet mapped
  player_name    text,
  position       text,
  jersey         text,
  espn_injury_status text,                  -- ESPN roster injury flag (fallback only)
  espn_injury_date   timestamptz,
  prev_team      text,                      -- team of the player's last game played
  team_changer   boolean,
  source         text not null,             -- espn_roster | box_listing (replay)
  run_id         text not null,
  fetched_at_utc timestamptz not null,
  primary key (snapshot_date, team, espn_player_id)
);

create table if not exists injury_reports (
  report_ts      timestamp not null,        -- ET wall clock printed in the PDF header
  game_date      date not null,
  team           text not null,             -- tricode
  player_name    text not null,             -- 'Last, First' as printed
  matchup        text,
  status         text not null,             -- Out | Doubtful | Questionable | Probable | Available
  reason         text,
  espn_player_id text,                      -- matched to the roster by name (null = unmatched)
  nba_player_id  bigint,
  report_url     text,
  fetched_at_utc timestamptz not null,
  primary key (report_ts, game_date, team, player_name)
);

create table if not exists espn_bios (        -- ESPN core athlete bio for players not in `players` yet
  espn_player_id text primary key,
  player_name text, birthdate date, height_in int, weight_lb int, position text,
  draft_year int, draft_round int, draft_number int, country text,
  fetched_at_utc timestamptz
);

create table if not exists projections (
  run_id         text not null,
  run_kind       text not null,
  mode           text not null,
  model_version  text not null,
  game_id        text not null,             -- ESPN event id
  game_date      date not null,
  tip_utc        timestamptz not null,
  asof_utc       timestamptz not null,
  team           text not null,
  opp            text,
  is_home        boolean,
  player_key     text not null,             -- nba_player_id, or 'e:<espn id>' if not yet mapped
  nba_player_id  bigint,
  espn_player_id text,
  player_name    text,
  pos_group      text,
  injury_status  text,                      -- last report <= asof (null = not listed)
  injury_source  text,                      -- official_report | espn_roster | none
  injury_report_ts timestamp,
  p_play         real not null,             -- placeholder table (Probable .93, Q .55, D .08, Out 0)
  confidence     text not null,             -- low | medium | normal
  confidence_reason text,
  team_changer   boolean,
  n_hist int, n_season int, games_since_return int,
  spread_home    real, total real,          -- line snapshot used (features later; not used by v1)
  -- projections conditional on playing
  proj_min real, proj_pts real, proj_reb real, proj_ast real, proj_fg3m real, proj_stl real,
  proj_blk real, proj_tov real, proj_pra real, proj_pr real, proj_pa real, proj_ra real,
  proj_fg2a real, proj_fg3a real, proj_fta real, proj_fg2m real, proj_ftm real, proj_oreb real, proj_dreb real,
  primary key (run_id, game_id, player_key)
);
create index if not exists projections_game on projections (game_id);
create index if not exists projections_date on projections (game_date);

create table if not exists grades (
  run_id      text not null,
  game_id     text not null,
  player_key  text not null,
  run_kind    text not null,
  mode        text not null,
  game_date   date not null,
  played      boolean not null,             -- min >= 1
  dq_excluded boolean not null,             -- team-game failed the quality gate: not graded
  p_play      real,
  confidence  text,
  act_min real, act_pts real, act_reb real, act_ast real, act_fg3m real, act_stl real, act_blk real,
  act_tov real, act_pra real, act_pr real, act_pa real, act_ra real,
  -- error = projection - actual (played and not dq_excluded only)
  err_min real, err_pts real, err_reb real, err_ast real, err_fg3m real, err_stl real, err_blk real,
  err_tov real, err_pra real, err_pr real, err_pa real, err_ra real,
  graded_utc  timestamptz not null,
  primary key (run_id, game_id, player_key)
);
create index if not exists grades_date on grades (game_date);

alter table pipeline_runs enable row level security;
alter table rosters enable row level security;
alter table injury_reports enable row level security;
alter table espn_bios enable row level security;
alter table projections enable row level security;
alter table grades enable row level security;
