-- Milestone 1 schema. Run once in the Supabase SQL editor (or psql). Idempotent.
-- Keys: games by ESPN game id (the daily source); nba_game_id kept for joins to stats.nba.com data.
-- Model features may only use box-score components (CLAUDE.md rule 7). research_* tables hold
-- stats.nba.com-only data for research and must never feed model features.

create table if not exists games (
  game_id        text primary key,          -- ESPN event id
  nba_game_id    text,                      -- null for ESPN-only games (e.g. NBA Cup final)
  season         text not null,
  season_type    text not null,             -- regular | playin | playoffs
  game_date      date not null,             -- ET
  tip_utc        timestamptz not null,
  home           text not null,
  away           text not null,
  home_score     int,
  away_score     int,
  n_ot           int,
  venue_id       text,
  neutral_site   boolean,
  nba_cup_final  boolean                    -- not in official season stats (BRef/nba_api omit it)
);
create index if not exists games_season_date on games (season, game_date);

create table if not exists player_games (
  game_id        text not null references games (game_id),
  espn_player_id text not null,              -- 'nba:<id>' if the player has no ESPN id yet
  nba_player_id  bigint,
  player_name    text,
  team           text not null,
  starter        boolean,
  did_not_play   boolean not null,           -- hindsight: labels/grading only, never a feature
  dnp_reason     text,
  min int, fg2m int, fg2a int, fg3m int, fg3a int, ftm int, fta int,
  oreb int, dreb int, ast int, stl int, blk int, tov int, pf int, pts int,
  source         text not null,              -- espn | cdn
  dq_flag        boolean not null default false,  -- true = excluded from training and grading
  primary key (game_id, espn_player_id)
);
create index if not exists player_games_nba_player on player_games (nba_player_id);

create table if not exists team_games (
  game_id text not null references games (game_id),
  team text not null, opp text not null, is_home boolean,
  fg2m int, fg2a int, fg3m int, fg3a int, ftm int, fta int, oreb int, dreb int,
  ast int, stl int, blk int, tov int, pf int, pts int, opp_pts int,
  poss real, game_poss real, pace real,      -- from box-score components
  source text not null,
  primary key (game_id, team)
);

create table if not exists game_lines (
  game_id text not null references games (game_id),
  source text not null,                      -- espn_pickcenter | espn_core | live snapshot sources later
  provider text,
  spread_home real,                          -- < 0: home favored
  total real,
  details text,
  fetched_at_utc timestamptz not null,
  is_historical_closing boolean not null,    -- known leak for backfill rows (CLAUDE.md "Known leaks")
  primary key (game_id, source, fetched_at_utc)
);

create table if not exists team_context (
  game_id text not null references games (game_id),
  team text not null, opp text, loc text,
  altitude_m int, high_altitude_visit boolean, games_last_7d int,
  days_rest int, b2b boolean, b2b_seq text, travel_km real, tz_shift_h real,
  opp_days_rest int, rest_diff int,
  primary key (game_id, team)
);

create table if not exists players (
  nba_player_id bigint primary key,
  espn_player_id text,
  player_name text,
  birthdate date, height_in int, weight_lb int, position text,
  draft_year int, draft_round int, draft_number int, country text  -- from ESPN core athlete
);

create table if not exists data_quality (
  dq_id text primary key,                    -- <espn_game_id>:<team>:<check>:<nba_player_id>
  season text,
  nba_game_id text,
  espn_game_id text not null,
  team text,
  nba_player_id bigint,
  "check" text not null,                     -- no_espn_box | pts_sum_mismatch | blank_stats_played_elsewhere
  detail text,
  status text not null,                      -- open | fixed
  resolution text,                           -- cdn | null
  attempts int,
  last_checked_utc timestamptz
);

-- research only (stats.nba.com advanced logs): never model features
create table if not exists research_player_adv (
  nba_game_id text not null, nba_player_id bigint not null, team text, season text, season_type text,
  min real, off_rating real, def_rating real, net_rating real, ast_pct real, ast_to real, ast_ratio real,
  oreb_pct real, dreb_pct real, reb_pct real, tm_tov_pct real, efg_pct real, ts_pct real, usg_pct real,
  pace real, pie real, poss int,
  primary key (nba_game_id, nba_player_id)
);

create table if not exists research_team_adv (
  nba_game_id text not null, team text not null, season text, season_type text,
  min real, off_rating real, def_rating real, net_rating real, ast_pct real, ast_to real, ast_ratio real,
  oreb_pct real, dreb_pct real, reb_pct real, tm_tov_pct real, efg_pct real, ts_pct real,
  pace real, pie real, poss int,
  primary key (nba_game_id, team)
);

-- size checks for the 500 MB free tier (called via PostgREST rpc)
create or replace function db_size() returns bigint language sql security definer as
  $$ select pg_database_size(current_database()) $$;
create or replace function table_sizes() returns table (table_name text, total_bytes bigint, n_rows bigint)
  language sql security definer as $$
  select c.relname::text, pg_total_relation_size(c.oid), c.reltuples::bigint
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where n.nspname = 'public' and c.relkind = 'r' order by 2 desc $$;
revoke execute on function db_size() from anon, authenticated;
revoke execute on function table_sizes() from anon, authenticated;

-- service-role writes only; enable RLS so the anon key (Lovable) sees nothing until views/policies are added (M10)
alter table games enable row level security;
alter table player_games enable row level security;
alter table team_games enable row level security;
alter table game_lines enable row level security;
alter table team_context enable row level security;
alter table players enable row level security;
alter table data_quality enable row level security;
alter table research_player_adv enable row level security;
alter table research_team_adv enable row level security;
