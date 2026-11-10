-- NCAAM (men's college basketball) game data + live game-line collection (2026-11-05). Data only: no model yet.
-- Run once in the Supabase SQL editor AFTER adding the PropLine key to Vault (name `propline_api_key`; the same key
-- as the PROPLINE_API_KEY GitHub secret; never paste it in chat or the repo). Re-runnable.
--
-- Live lines need no GitHub Actions minutes: pg_cron runs ops.ncaab_tick() every 5 min, which calls PropLine through
-- pg_net (one request returns the whole slate: moneyline, spread and total for every game and book) and parses the
-- response in SQL on the next tick:
--   slot     hourly at :12, around the clock (8 AM - midnight until 2026-11-10; books post and move fresh college
--            openers overnight), when a game tips in the next 36 h (or once a day to discover games)
--   closing  8-13 min before each distinct tip time (games tipping together share one request)
-- Rows are change-only per (event, book, market): a row is stored only when the line / prices / suspension changed;
-- a fetch within 30 min of a game's tip stores every line (is_closing). PropLine quota: every request is counted in
-- prop_api_usage (same row as the NBA collector, same 700/day cap).
-- Daily Python jobs (scripts/ncaab.py, run inside the morning lines.yml run) fill ncaab_games / ncaab_team_games
-- (ESPN scores + team box scores), the PropLine-team -> ESPN-team crosswalk and ncaab_events.game_id.

create extension if not exists pg_cron with schema pg_catalog;
create extension if not exists pg_net with schema extensions;
create schema if not exists ops;

-- ---------------------------------------------------------------- ESPN side (Python fills these)
create table if not exists public.ncaab_teams (
  espn_team_id   text primary key,
  display_name   text not null,             -- 'North Texas Mean Green'
  location       text,                      -- 'North Texas'
  name           text,                      -- 'Mean Green'
  abbreviation   text,
  conference_id  text,
  updated_utc    timestamptz not null default now()
);

create table if not exists public.ncaab_games (
  game_id          text primary key,         -- ESPN event id
  season           int not null,             -- ESPN season year (2027 = 2026-27)
  season_type      int,                      -- 2 regular, 3 postseason
  game_date        date not null,            -- ET
  tip_utc          timestamptz not null,
  home_id          text not null,
  away_id          text not null,
  neutral_site     boolean,
  conference_game  boolean,
  venue_id         text,
  home_score       int,
  away_score       int,
  n_ot             int,
  status           text,                     -- STATUS_FINAL, STATUS_SCHEDULED, STATUS_POSTPONED ...
  notes            text,                     -- tournament / event headline
  source           text not null,            -- espn | sdv (sportsdataverse backfill)
  updated_utc      timestamptz not null default now()
);
create index if not exists ncaab_games_date on public.ncaab_games (game_date);

create table if not exists public.ncaab_team_games (   -- one row per team per game (box score)
  game_id   text not null,
  team_id   text not null,
  opp_id    text not null,
  home_away text,
  pts int, fgm int, fga int, fg3m int, fg3a int, ftm int, fta int, oreb int, dreb int, ast int, stl int, blk int,
  tov int, pf int,
  source    text not null,
  primary key (game_id, team_id)
);

-- historical pregame lines (ESPN pickcenter / core odds; mostly closing, some with opening): backfill + live ESPN
create table if not exists public.ncaab_lines_hist (
  game_id        text not null,
  provider       text not null,
  spread_home    real,                       -- home team's spread (negative = home favored)
  total          real,
  ml_home        int,
  ml_away        int,
  open_spread_home real,
  open_total     real,
  source         text not null,              -- summary | core | scoreboard
  fetched_utc    timestamptz not null default now(),
  primary key (game_id, provider)
);

-- ---------------------------------------------------------------- PropLine side (SQL fills these)
create table if not exists public.ncaab_events (
  propline_event_id text primary key,
  home_team      text not null,              -- PropLine names, e.g. 'North Texas Mean Green'
  away_team      text not null,
  home_key       text,
  away_key       text,
  commence_utc   timestamptz not null,
  game_id        text,                       -- ESPN game, filled by scripts/ncaab.py (crosswalk + tip time)
  first_seen_utc timestamptz not null default now(),
  last_seen_utc  timestamptz not null default now()
);
create index if not exists ncaab_events_commence on public.ncaab_events (commence_utc);

create table if not exists public.ncaab_lines (
  propline_event_id text not null,
  book          text not null,
  market        text not null check (market in ('ml', 'spread', 'total')),
  line          real,                        -- spread: home team's point; total: the total; ml: null
  price_a       int,                         -- ml / spread: home price; total: over price
  price_b       int,                         -- ml / spread: away price; total: under price
  suspended     boolean not null default false,
  is_closing    boolean not null default false,
  change_kind   text,                        -- opening | line | price | suspension | unchanged (closing re-store)
  fetched_at    timestamptz not null,
  primary key (propline_event_id, book, market, fetched_at)
);

create table if not exists public.ncaab_lines_state (   -- each key's current line (change-only comparison)
  propline_event_id text not null,
  book text not null,
  market text not null,
  line real, price_a int, price_b int, suspended boolean not null default false,
  fetched_at timestamptz not null,
  primary key (propline_event_id, book, market)
);

create table if not exists public.ncaab_team_xwalk (     -- PropLine team name -> ESPN team (scripts/ncaab.py)
  propline_name  text primary key,
  espn_team_id   text,                       -- null = unmapped (logged, never dropped)
  method         text,                       -- exact | normalized | game_match | manual
  updated_utc    timestamptz not null default now()
);

create table if not exists public.ncaab_runs (           -- scripts/ncaab.py daily (once per ET day)
  run_date     date primary key,
  started_utc  timestamptz not null,
  finished_utc timestamptz,
  status       text not null,              -- running | ok | error
  detail       text
);

do $$
declare t text;
begin
  foreach t in array array['ncaab_teams', 'ncaab_games', 'ncaab_team_games', 'ncaab_lines_hist', 'ncaab_events',
                           'ncaab_lines', 'ncaab_lines_state', 'ncaab_team_xwalk', 'ncaab_runs'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from public, anon, authenticated', t);
    execute format('grant all on public.%I to service_role', t);
  end loop;
end $$;

-- ---------------------------------------------------------------- fetch log + parser
create table if not exists ops.ncaab_fetches (
  request_id    bigint primary key,
  reason        text not null,               -- 'slot HH:MM' | 'closing HH:MM'
  et_date       date not null,
  requested_utc timestamptz not null,
  status_code   int,
  parsed_utc    timestamptz,
  events        int,
  rows_stored   int,
  daily_used    int                          -- PropLine x-daily-used header
);
alter table ops.ncaab_fetches enable row level security;
revoke all on ops.ncaab_fetches from public, anon, authenticated;
create table if not exists ops.ncaab_dispatches (   -- each slot / tip time fires once per ET day
  et_date    date not null,
  reason     text not null,
  request_id bigint not null,
  primary key (et_date, reason)
);
alter table ops.ncaab_dispatches enable row level security;
revoke all on ops.ncaab_dispatches from public, anon, authenticated;

create or replace function ops.ncaab_parse(p_request_id bigint, p_body jsonb, p_fetched timestamptz)
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare n int;
begin
  -- events seen (names + tip time; game_id is mapped by Python)
  insert into ncaab_events (propline_event_id, home_team, away_team, home_key, away_key, commence_utc, last_seen_utc)
  select e->>'id', e->>'home_team', e->>'away_team', e->>'home_team_key', e->>'away_team_key',
         (e->>'commence_time')::timestamptz, p_fetched
  from jsonb_array_elements(p_body) e
  where coalesce((e->>'is_outright')::boolean, false) = false and e->>'home_team' is not null
  on conflict (propline_event_id) do update
    set commence_utc = excluded.commence_utc, last_seen_utc = excluded.last_seen_utc,
        home_team = excluded.home_team, away_team = excluded.away_team;

  drop table if exists _cur;                     -- several responses can be parsed in one tick
  create temp table _cur as
  with ev as (
    select e->>'id' as eid, (e->>'commence_time')::timestamptz as tip, e->'bookmakers' as bms
    from jsonb_array_elements(p_body) e
    where coalesce((e->>'is_outright')::boolean, false) = false
  ),
  mk as (
    select ev.eid, ev.tip, b->>'key' as book, m
    from ev, jsonb_array_elements(ev.bms) b, jsonb_array_elements(b->'markets') m
    where m->>'key' in ('h2h', 'spreads', 'totals') and coalesce(m->>'line_type', 'main') = 'main' and m->>'period' is null
  ),
  oc as (
    select mk.eid, mk.tip, mk.book,
           case mk.m->>'key' when 'h2h' then 'ml' when 'spreads' then 'spread' else 'total' end as market,
           mk.m->>'suspended_at' is not null as suspended,
           coalesce(o->>'side', lower(o->>'name')) as side, (o->>'point')::real as point, (o->>'price')::numeric as price
    from mk, jsonb_array_elements(mk.m->'outcomes') o
  )
  select eid, tip, book, market, bool_or(suspended) as suspended,
         max(case when side in ('home', 'over') then point end)                       as line,
         max(case when side in ('home', 'over') then price end)::int                  as price_a,
         max(case when side in ('away', 'under') then price end)::int                 as price_b
  from oc
  group by eid, tip, book, market
  having max(case when side in ('home', 'over') then price end) is not null
     and abs(max(case when side in ('home', 'over') then price end)) <= 2000          -- placeholder prices out
     and abs(coalesce(max(case when side in ('away', 'under') then price end), 0)) <= 2000;

  insert into ncaab_lines (propline_event_id, book, market, line, price_a, price_b, suspended, is_closing, change_kind, fetched_at)
  select c.eid, c.book, c.market, case when c.market = 'ml' then null else c.line end, c.price_a, c.price_b, c.suspended,
         c.tip - p_fetched <= interval '30 minutes',
         case when s.propline_event_id is null then 'opening'
              when c.market <> 'ml' and c.line is distinct from s.line then 'line'
              when c.suspended is distinct from s.suspended then 'suspension'
              when c.price_a is distinct from s.price_a or c.price_b is distinct from s.price_b then 'price'
              else 'unchanged' end,
         p_fetched
  from _cur c
  left join ncaab_lines_state s on s.propline_event_id = c.eid and s.book = c.book and s.market = c.market
  where c.tip > p_fetched                                                              -- pregame only
    and (s.propline_event_id is null
         or (c.market <> 'ml' and c.line is distinct from s.line)
         or c.price_a is distinct from s.price_a or c.price_b is distinct from s.price_b
         or c.suspended is distinct from s.suspended
         or c.tip - p_fetched <= interval '30 minutes')
  on conflict do nothing;
  get diagnostics n = row_count;

  insert into ncaab_lines_state (propline_event_id, book, market, line, price_a, price_b, suspended, fetched_at)
  select eid, book, market, case when market = 'ml' then null else line end, price_a, price_b, suspended, p_fetched
  from _cur where tip > p_fetched
  on conflict (propline_event_id, book, market) do update
    set line = excluded.line, price_a = excluded.price_a, price_b = excluded.price_b,
        suspended = excluded.suspended, fetched_at = excluded.fetched_at;
  return n;
end;
$$;
revoke all on function ops.ncaab_parse(bigint, jsonb, timestamptz) from public, anon, authenticated;

create or replace function ops.ncaab_tick(p_now timestamptz default now(), p_dry_run boolean default false)
returns text[]
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et      timestamp := p_now at time zone 'America/New_York';
  d       date := et::date;
  mm      int := extract(minute from et)::int;
  r       record;
  reasons text[] := '{}';
  why     text;
  key     text;
  rid     bigint;
  books   text := 'pinnacle,draftkings,fanduel,fanatics,betrivers,thescorebet,betonlineag,bovada,kalshi,polymarket';
  used    int;
  usage   date := (p_now at time zone 'UTC')::date;
  hdr     jsonb;
begin
  -- 1. parse responses that have arrived (pg_net keeps them ~6 h)
  for r in select f.request_id, f.requested_utc, h.status_code, h.content, h.headers
           from ops.ncaab_fetches f join net._http_response h on h.id = f.request_id
           where f.parsed_utc is null loop
    hdr := r.headers;
    update ops.ncaab_fetches
       set status_code = r.status_code, parsed_utc = p_now,
           daily_used = nullif(regexp_replace(coalesce(hdr->>'x-daily-used', hdr->>'X-Daily-Used', ''), '\D', '', 'g'), '')::int,
           events = case when r.status_code = 200 then jsonb_array_length(r.content::jsonb) end,
           rows_stored = case when r.status_code = 200 then ops.ncaab_parse(r.request_id, r.content::jsonb, r.requested_utc) end
     where request_id = r.request_id;
  end loop;

  -- 2. what is due (hourly slot around the clock + closing snapshots)
  if mm between 12 and 16
     and (exists (select 1 from ncaab_events where commence_utc between p_now and p_now + interval '36 hours')
          or not exists (select 1 from ops.ncaab_dispatches where et_date = d)) then
    reasons := reasons || format('slot %s', to_char(date_trunc('hour', et) + interval '12 minutes', 'HH24:MI'));
  end if;
  for r in select distinct commence_utc from ncaab_events
           where commence_utc - p_now between interval '8 minutes' and interval '13 minutes' loop
    reasons := reasons || format('closing %s', to_char(r.commence_utc at time zone 'America/New_York', 'HH24:MI'));
  end loop;
  select coalesce(array_agg(x), '{}') into reasons from unnest(reasons) x
  where not exists (select 1 from ops.ncaab_dispatches where et_date = d and reason = x);
  if cardinality(reasons) = 0 or p_dry_run then
    return reasons;
  end if;

  -- 3. quota (shared with the NBA collector: prop_api_usage, cap 700 / UTC day)
  select greatest(coalesce(requests, 0), coalesce(propline_used, 0)) into used from prop_api_usage where usage_date = usage;
  if coalesce(used, 0) + 1 > 700 then
    raise warning 'ops.ncaab_tick: PropLine daily cap reached; skipped %', reasons;
    return '{}';
  end if;
  select decrypted_secret into key from vault.decrypted_secrets where name = 'propline_api_key';
  if key is null then
    raise warning 'ops.ncaab_tick: Vault secret propline_api_key missing; nothing fetched';
    return '{}';
  end if;

  rid := net.http_get(
    url := 'https://api.prop-line.com/v1/sports/basketball_ncaab/odds',
    params := jsonb_build_object('markets', 'h2h,spreads,totals', 'bookmakers', books),
    headers := jsonb_build_object('X-API-Key', trim(key)),
    timeout_milliseconds := 60000);
  insert into ops.ncaab_fetches (request_id, reason, et_date, requested_utc)
  values (rid, array_to_string(reasons, ', '), d, p_now);
  foreach why in array reasons loop
    insert into ops.ncaab_dispatches values (d, why, rid) on conflict do nothing;
  end loop;
  insert into prop_api_usage (usage_date, requests, cap, updated_utc)
  values (usage, 1, 700, p_now)
  on conflict (usage_date) do update set requests = prop_api_usage.requests + 1, updated_utc = p_now;

  delete from ops.ncaab_fetches where et_date < d - 30;
  delete from ops.ncaab_dispatches where et_date < d - 30;
  return reasons;
end;
$$;
revoke all on function ops.ncaab_tick(timestamptz, boolean) from public, anon, authenticated;

select cron.schedule('nbaprops-ncaab-lines', '*/5 * * * *', 'select ops.ncaab_tick()');

-- Check:  select reason, requested_utc, status_code, events, rows_stored, daily_used from ops.ncaab_fetches
--         where request_id > 0 order by requested_utc desc limit 10;
--         select count(*), count(distinct propline_event_id) from ncaab_lines where fetched_at > now() - interval '1 day';
