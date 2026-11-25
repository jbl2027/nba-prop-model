set statement_timeout = '15min';   -- the SQL editor's default is too short for the rebuild below
-- Stored results for the heavy dashboard views. Run in the Supabase SQL editor after 007, 010, 012 and 013 (and
-- again after re-running any of them). Re-runnable: rebuilds its own tables from scratch, then refreshes every date.
--
-- The dashboard keeps reading the same view names and columns; each view below now selects from a stored table:
--   v_edges, prop_edges_grouped            today's board (store_edges, store_edges_grouped; today's games only)
--   v_edge_flags, v_line_movement          per game (store_edge_flags, store_line_movement)
--   v_clv_offers, v_clv_props              per game (store_clv_offers, store_clv_props); `started` computed at read
--   v_clv_daily, v_clv_by_market, v_clv_by_book   per date (store_clv_*)
--   v_edge_summary                          all time (store_edge_summary)
-- v_clv and v_edge_results stay views (on the stored flags; v_edge_results joins grades by primary key).
-- The *_live views (007/010/012/013) compute the same rows; refresh_dashboard_store() runs them one game at a time
-- (game_id filter: only that game's projections and lines are read) and swaps the rows in.
--
-- Refresh triggers:
--   1. scripts/lines.py, after every collection run: refresh_dashboard_store(array[today]) (service key RPC).
--   2. pg_cron 'nbaprops-dashboard-tick' every 5 min: refreshes when a pipeline / lines run finished or a game
--      tipped since the last refresh (new projections, closing lines once a game tips, grades overnight).
--   3. pg_cron 'nbaprops-dashboard-overnight' 08:15 UTC (4:15 AM EDT / 3:15 AM EST): final closing lines.
-- A date is final once refreshed more than 1 h after its last tip; final dates are not recomputed by triggers 2-3
-- (refresh_dashboard_store(p_all => true) rebuilds everything, e.g. after a view change).
-- Check it:  select * from store_refresh_runs order by started_utc desc limit 10;

create extension if not exists pg_cron with schema pg_catalog;

-- ---------------------------------------------------------------- indexes on the raw tables (filters and joins)
create index if not exists prop_lines_game_player_time on prop_lines (game_id, player_key, fetched_at);
create index if not exists prop_lines_game_closing on prop_lines (game_id, fetched_at) where is_closing;
create index if not exists prop_snapshots_game_time on prop_snapshots (game_id, fetched_at);
create index if not exists prop_events_date on prop_events (game_date);
create index if not exists prop_events_tip on prop_events (tip_utc);
create index if not exists projections_date_kind on projections (game_date, run_kind);
create index if not exists games_date on games (game_date);

-- ---------------------------------------------------------------- point the views back at *_live, rebuild tables
create or replace view v_edges as select * from edges_live;
create or replace view prop_edges_grouped as select * from edges_grouped_live;
create or replace view v_edge_flags as select * from edge_flags_live;
create or replace view v_line_movement as select * from line_movement_live;
create or replace view v_edge_summary as select * from edge_summary_live;
create or replace view v_clv_offers as select * from clv_offers_live;
create or replace view v_clv_props as select * from clv_props_live;
create or replace view v_clv_daily as select * from clv_daily_live;
create or replace view v_clv_by_market as select * from clv_by_market_live;
create or replace view v_clv_by_book as select * from clv_by_book_live;

drop table if exists store_edges, store_edges_grouped, store_edge_flags, store_line_movement, store_edge_summary,
  store_clv_offers, store_clv_props, store_clv_daily, store_clv_by_market, store_clv_by_book;
create table store_edges          as select * from edges_live with no data;
create table store_edges_grouped  as select * from edges_grouped_live with no data;
create table store_edge_flags     as select * from edge_flags_live with no data;
create table store_line_movement  as select * from line_movement_live with no data;
create table store_edge_summary   as select * from edge_summary_live with no data;
create table store_clv_offers     as select * from clv_offers_live with no data;
create table store_clv_props      as select * from clv_props_live with no data;
create table store_clv_daily      as select * from clv_daily_live with no data;
create table store_clv_by_market  as select * from clv_by_market_live with no data;
create table store_clv_by_book    as select * from clv_by_book_live with no data;

create index store_edges_game on store_edges (game_id);
create index store_edges_date on store_edges (game_date, market);
create index store_edges_grouped_game on store_edges_grouped (game_id);
create index store_edges_grouped_date on store_edges_grouped (game_date, market);
create index store_edge_flags_game on store_edge_flags (game_id, player_key);
create index store_edge_flags_date on store_edge_flags (game_date, market, book);
create index store_edge_flags_run on store_edge_flags (run_id, game_id, player_key);
create index store_line_movement_game on store_line_movement (game_id, player_key);
create index store_line_movement_date on store_line_movement (game_date, market, book);
create index store_clv_offers_game on store_clv_offers (game_id, player_key);
create index store_clv_offers_date on store_clv_offers (game_date, market, book);
create index store_clv_props_game on store_clv_props (game_id, player_key);
create index store_clv_props_date on store_clv_props (game_date, market, book);
create index store_clv_daily_date on store_clv_daily (game_date);
create index store_clv_by_market_date on store_clv_by_market (game_date, market);
create index store_clv_by_book_date on store_clv_by_book (game_date, book);

create table if not exists store_refresh_log (    -- per date: last refresh, final = refreshed > 1 h after last tip
  game_date     date primary key,
  refreshed_utc timestamptz not null,
  games         int not null,
  final         boolean not null
);
create table if not exists store_refresh_runs (   -- one row per refresh (30 days kept)
  started_utc   timestamptz primary key,
  ms            int not null,
  dates         date[] not null,
  games         int not null,
  caller        text
);
truncate store_refresh_log;

alter table store_edges enable row level security;
alter table store_edges_grouped enable row level security;
alter table store_edge_flags enable row level security;
alter table store_line_movement enable row level security;
alter table store_edge_summary enable row level security;
alter table store_clv_offers enable row level security;
alter table store_clv_props enable row level security;
alter table store_clv_daily enable row level security;
alter table store_clv_by_market enable row level security;
alter table store_clv_by_book enable row level security;
alter table store_refresh_log enable row level security;
alter table store_refresh_runs enable row level security;
revoke all on store_edges, store_edges_grouped, store_edge_flags, store_line_movement, store_edge_summary,
  store_clv_offers, store_clv_props, store_clv_daily, store_clv_by_market, store_clv_by_book, store_refresh_log,
  store_refresh_runs from anon, authenticated;

-- ---------------------------------------------------------------- refresh
-- p_dates: ET game dates to recompute (lines.py passes today). Default: today plus the last 7 days' dates that are
-- not final. p_all: every date. Runs as its owner; only the service role may call it.
create or replace function refresh_dashboard_store(p_dates date[] default null, p_all boolean default false,
                                                   p_caller text default null)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
set enable_nestloop = off     -- per game the inputs are small; nested loops re-ran the closing-line windows per row
as $$
declare
  t0    timestamptz := clock_timestamp();
  today date := (now() at time zone 'America/New_York')::date;
  ds    date[];
  d     date;
  g     text;
  n     int;
  total int := 0;
  last_tip timestamptz;
begin
  perform pg_advisory_xact_lock(hashtext('refresh_dashboard_store'));
  if p_all then
    select coalesce(array_agg(x order by x), '{}') into ds
    from (select game_date x from prop_events union select game_date from projections where run_kind = 'live') s;
  elsif p_dates is not null then
    ds := p_dates;
  else
    select coalesce(array_agg(x order by x), '{}') into ds from (
      select today x
      union select game_date from prop_events where game_date between today - 7 and today - 1
      union select game_date from projections where run_kind = 'live' and game_date between today - 7 and today - 1
    ) s
    where s.x = today or not exists (select 1 from store_refresh_log r where r.game_date = s.x and r.final);
  end if;

  delete from store_edges where game_date < today;            -- the board holds today only
  delete from store_edges_grouped where game_date < today;

  foreach d in array ds loop
    delete from store_edge_flags where game_date = d;
    delete from store_line_movement where game_date = d;
    delete from store_clv_offers where game_date = d;
    delete from store_clv_props where game_date = d;
    delete from store_clv_daily where game_date = d;
    delete from store_clv_by_market where game_date = d;
    delete from store_clv_by_book where game_date = d;
    if d = today then
      delete from store_edges where game_date = d;
      delete from store_edges_grouped where game_date = d;
    end if;
    n := 0;
    for g in select game_id from prop_events where game_date = d
             union select game_id from projections where run_kind = 'live' and game_date = d loop
      -- literal game_id (custom plan): the filter reaches projections / prop_lines inside the *_live views
      execute format('insert into store_edge_flags select * from edge_flags_live where game_id = %L', g);
      execute format('insert into store_line_movement select * from line_movement_live where game_id = %L', g);
      execute format('insert into store_clv_offers select * from clv_offers_live where game_id = %L', g);  -- reads stored flags
      execute format('insert into store_clv_props select * from clv_props_live where game_id = %L', g);    -- reads stored offers
      if d = today then
        execute format('insert into store_edges select * from edges_live where game_id = %L', g);
        execute format('insert into store_edges_grouped select * from edges_grouped_live where game_id = %L', g);
      end if;
      n := n + 1;
    end loop;
    execute format('insert into store_clv_daily select * from clv_daily_live where game_date = %L', d);
    execute format('insert into store_clv_by_market select * from clv_by_market_live where game_date = %L', d);
    execute format('insert into store_clv_by_book select * from clv_by_book_live where game_date = %L', d);
    select max(t) into last_tip from (select max(tip_utc) t from prop_events where game_date = d
                                      union all select max(tip_utc) from projections where run_kind = 'live' and game_date = d) s;
    insert into store_refresh_log values (d, t0, n, coalesce(last_tip < t0 - interval '1 hour', true))
    on conflict (game_date) do update set refreshed_utc = excluded.refreshed_utc, games = excluded.games, final = excluded.final;
    total := total + n;
  end loop;

  delete from store_edge_summary where true;   -- all time, from the stored flags + grades ("where": API calls
                                                -- run with pg-safeupdate, which rejects a DELETE without one)
  insert into store_edge_summary select * from edge_summary_live;

  insert into store_refresh_runs values (t0, (extract(epoch from clock_timestamp() - t0) * 1000)::int, ds, total, p_caller)
  on conflict (started_utc) do nothing;
  delete from store_refresh_runs where started_utc < now() - interval '30 days';
  return jsonb_build_object('dates', ds, 'games', total, 'ms', (extract(epoch from clock_timestamp() - t0) * 1000)::int);
end;
$$;
revoke all on function refresh_dashboard_store(date[], boolean, text) from public, anon, authenticated;
grant execute on function refresh_dashboard_store(date[], boolean, text) to service_role;

-- pg_cron tick: refresh when anything the stored views depend on changed since the last refresh
create or replace function dashboard_store_tick()
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  last timestamptz := (select max(started_utc) from store_refresh_runs);
begin
  if last is null
     or exists (select 1 from pipeline_runs where finished_utc > last)                  -- projections, grades
     or exists (select 1 from prop_runs where finished_utc > last)                      -- lines (if its own call failed)
     or exists (select 1 from prop_events where tip_utc > last and tip_utc <= now())    -- a game tipped: closing lines
  then
    return refresh_dashboard_store(p_caller => 'tick');
  end if;
  return null;
end;
$$;
revoke all on function dashboard_store_tick() from public, anon, authenticated;

-- ---------------------------------------------------------------- the dashboard views read the stored tables
create or replace view v_edges as
select * from store_edges where game_date = (now() at time zone 'America/New_York')::date;
create or replace view prop_edges_grouped as
select * from store_edges_grouped where game_date = (now() at time zone 'America/New_York')::date;
create or replace view v_edge_flags as select * from store_edge_flags;
create or replace view v_line_movement as select * from store_line_movement;
create or replace view v_edge_summary as select * from store_edge_summary;
create or replace view v_clv_offers as
select game_date, game_id, tip_utc, tip_utc <= now() as started, matchup, season_type, player_key, player_name, market, stat,
       book, is_dfs, flagged_at, line_fetched_at, edge_type, model_side, edge_bucket, edge_ratio, prob_edge, projection,
       confidence, p_play, flag_line, flag_price, flag_no_vig, closing_line, closing_price, closing_no_vig, closing_source,
       closing_snapshot_utc, closing_minutes_before_tip, has_closing, same_line, line_clv, price_clv, clv_direction
from store_clv_offers;
create or replace view v_clv_props as
select game_date, game_id, tip_utc, tip_utc <= now() as started, matchup, season_type, player_key, player_name, market, stat,
       model_side, book, is_dfs, book_count, flagged_at, line_fetched_at, edge_type, edge_bucket, edge_ratio, prob_edge,
       projection, confidence, p_play, flag_line, flag_price, flag_no_vig, closing_line, closing_price, closing_no_vig,
       closing_source, closing_snapshot_utc, closing_minutes_before_tip, consensus_books, has_closing, same_line, line_clv,
       price_clv, clv_direction
from store_clv_props;
create or replace view v_clv_daily as select * from store_clv_daily;
create or replace view v_clv_by_market as select * from store_clv_by_market;
create or replace view v_clv_by_book as select * from store_clv_by_book;

-- ---------------------------------------------------------------- schedule + first fill
select cron.schedule('nbaprops-dashboard-tick', '*/5 * * * *', 'select dashboard_store_tick()');
select cron.schedule('nbaprops-dashboard-overnight', '15 8 * * *', $$select refresh_dashboard_store(p_caller => 'overnight')$$);
-- First fill = today only: the full rebuild (p_all => true) times out in the SQL editor (2026-11-24). Fill the other dates
-- in batches right after this file, one week per run, e.g.
--   select refresh_dashboard_store(array(select generate_series(date '2026-10-01', date '2026-10-07', interval '1 day')::date), p_caller => 'backfill');
select refresh_dashboard_store(array[(now() at time zone 'America/New_York')::date], p_caller => 'sql/014');
