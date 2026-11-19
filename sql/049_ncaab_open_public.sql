-- 049: NCAAM (2026-11-19, user): (1) a second paper log at each game's FIRST posted lines ("night before"), next to the
-- 10 AM log, so the review can compare bet timing; (2) team ratings table (filled by `python -m scripts.ncaab predict`);
-- (3) public read-only views for the site's college page: model line vs market line (no picks, no record), ratings.
-- Re-runnable. Needs 048.

-- ---------------------------------------------------------------- 1. opener log
alter table ops.ncaab_paper_runs add column if not exists mode text not null default 'am';
alter table ops.ncaab_paper_runs drop constraint if exists ncaab_paper_runs_pkey;
alter table ops.ncaab_paper_runs add primary key (run_date, mode);

drop function if exists ops.ncaab_paper_log(date, timestamptz);
drop function if exists ops.ncaab_paper_close(date);
drop function if exists ops.ncaab_lines_at(date, timestamptz, boolean);

create or replace function ops.ncaab_lines_at(p_date date, p_at timestamptz, p_mode text default 'at')
returns table (game_id text, market text, book text, line double precision, ph int, pa int, fetched_at timestamptz)
language sql stable
set search_path = public, ops, pg_catalog
as $$
  -- each sportsbook's line per game + market, on ESPN's home team:
  --   'at' = latest at or before p_at; 'close' = last before tip; 'first' = the book's first posting (before tip)
  with ev as (
    select e.propline_event_id, e.game_id, g.tip_utc, (x.espn_team_id = g.away_id) as flip
    from ncaab_events e
    join ncaab_games g on g.game_id = e.game_id
    left join ncaab_team_xwalk x on x.propline_name = e.home_team
    where g.game_date = p_date
  ), r as (
    select ev.game_id, l.market, l.book, l.line, l.price_a, l.price_b, l.suspended, l.fetched_at, ev.flip,
           row_number() over (partition by ev.game_id, l.book, l.market
                              order by case when p_mode = 'first' then l.fetched_at end asc,
                                       case when p_mode <> 'first' then l.fetched_at end desc) as rn
    from ncaab_lines l join ev on ev.propline_event_id = l.propline_event_id
    where l.book in ('betonlineag', 'betrivers', 'bovada', 'draftkings', 'fanatics', 'fanduel', 'pinnacle', 'thescorebet')
      and l.fetched_at < ev.tip_utc and (p_mode <> 'at' or l.fetched_at <= p_at)
      and (p_mode <> 'first' or not l.suspended)
  )
  select r.game_id, r.market, r.book,
         (case when r.market = 'spread' and r.flip then -r.line else r.line end)::double precision,
         case when r.market <> 'total' and r.flip then r.price_b else r.price_a end,
         case when r.market <> 'total' and r.flip then r.price_a else r.price_b end,
         r.fetched_at
  from r where r.rn = 1 and not r.suspended
$$;

create or replace function ops.ncaab_paper_log(p_date date, p_now timestamptz default now(), p_mode text default 'am')
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  n int;
  at10 timestamptz := (p_date + time '10:00') at time zone 'America/New_York';
  sfx text := case when p_mode = 'open' then '_open' else '' end;
begin
  with ln as (select * from ops.ncaab_lines_at(p_date, least(at10, p_now), case when p_mode = 'open' then 'first' else 'at' end)),
  med as (
    select game_id, market, percentile_cont(0.5) within group (order by line) as line, count(distinct book) as nb
    from ln where market in ('spread', 'total') and line is not null group by game_id, market
  ),
  mlb as (
    select game_id, max(ph) filter (where abs(ph) <= 3000) as ph, max(pa) filter (where abs(pa) <= 3000) as pa,
           count(distinct book) as nb
    from ln where market = 'ml' and ph is not null and pa is not null group by game_id
  ),
  pr as (
    select p.* from ncaab_predictions p join ncaab_games g on g.game_id = p.game_id
    where p.game_date = p_date and p.created_utc <= p_now and g.tip_utc > p_now
  ),
  cs as (select * from ncaab_rule_config where market = 'spread'),
  ct as (select * from ncaab_rule_config where market = 'total'),
  sp as (
    select pr.game_id, 'spread'::text as market, 'model'::text as rule, m.line, -110 as price, pr.model_margin as mv,
           -m.line as kv, cs.a + cs.w * (pr.model_margin + m.line) as edge, cs.sd, cs.ev_min, m.nb
    from pr join med m on m.game_id = pr.game_id and m.market = 'spread' cross join cs
  ),
  tt as (
    select pr.game_id, 'total'::text, 'model'::text, m.line, -110, pr.model_total, m.line,
           ct.a + ct.w * (pr.model_total - m.line), ct.sd, ct.ev_min, m.nb
    from pr join med m on m.game_id = pr.game_id and m.market = 'total' cross join ct
  ),
  st as (select x.*, ops.ncdf(abs(x.edge) / x.sd) as p from (select * from sp union all select * from tt) x),
  st2 as (
    select st.*, st.p * (1 + 100.0 / 110) - 1 as ev,
           case when st.market = 'spread' then (case when st.edge >= 0 then 'home' else 'away' end)
                else (case when st.edge >= 0 then 'over' else 'under' end) end as side
    from st
  ),
  ml as (
    select pr.game_id, r.market as rmkt, b.ph, b.pa, b.nb, pr.model_margin, -m.line as kv,
           case when r.market = 'ml_model' then -m.line + r.a + r.w * (pr.model_margin + m.line) else -m.line end as fair,
           r.sd, r.ev_min
    from pr join med m on m.game_id = pr.game_id and m.market = 'spread'
    join mlb b on b.game_id = pr.game_id
    cross join (select * from ncaab_rule_config where market in ('ml_model', 'ml_mismatch')) r
  ),
  ml2 as (
    select ml.*, ops.ncdf(ml.fair / ml.sd) as ph_p,
           case when ml.ph > 0 then 1 + ml.ph / 100.0 else 1 + 100.0 / -ml.ph end as dh,
           case when ml.pa > 0 then 1 + ml.pa / 100.0 else 1 + 100.0 / -ml.pa end as da
    from ml
  ),
  ml3 as (select ml2.*, ml2.ph_p * ml2.dh - 1 as evh, (1 - ml2.ph_p) * ml2.da - 1 as eva from ml2),
  allb as (
    select game_id, market, rule || sfx as rule, side, line, price, mv, kv, edge, p, ev, nb from st2 where ev >= ev_min
    union all
    select game_id, 'ml', (case when rmkt = 'ml_model' then 'model' else 'mismatch' end) || sfx,
           case when evh >= eva then 'home' else 'away' end, null, case when evh >= eva then ph else pa end,
           model_margin, kv, fair, case when evh >= eva then ph_p else 1 - ph_p end, greatest(evh, eva), nb
    from ml3 where greatest(evh, eva) >= ev_min
  )
  insert into ncaab_paper_bets (game_date, game_id, market, rule, side, line, price, model_value, market_value, edge, p, ev,
                                n_books, logged_utc)
  select p_date, game_id, market, rule, side, line, price, mv, kv, edge, p, ev, nb, p_now from allb
  on conflict do nothing;
  get diagnostics n = row_count;
  insert into ops.ncaab_paper_runs (run_date, logged_utc, n, mode) values (p_date, p_now, n, p_mode)
  on conflict (run_date, mode) do update set logged_utc = excluded.logged_utc, n = excluded.n;
  return n;
end;
$$;

create or replace function ops.ncaab_paper_close(p_date date)
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare n int;
begin
  with ln as (select * from ops.ncaab_lines_at(p_date, now(), 'close')),
  c as (
    select game_id, market,
           coalesce(max(line) filter (where book = 'pinnacle'), percentile_cont(0.5) within group (order by line)) as cline,
           max(case when book = 'pinnacle' and market = 'ml' and ph is not null and pa is not null then
             (case when ph < 0 then -ph / (100.0 - ph) else 100.0 / (ph + 100) end)
             / ((case when ph < 0 then -ph / (100.0 - ph) else 100.0 / (ph + 100) end)
                + (case when pa < 0 then -pa / (100.0 - pa) else 100.0 / (pa + 100) end)) end) as nv
    from ln group by game_id, market
  )
  update ncaab_paper_bets b set close_line = c.cline, close_nv = c.nv, closed_utc = now()
  from c where b.game_date = p_date and b.closed_utc is null and c.game_id = b.game_id and c.market = b.market;
  get diagnostics n = row_count;
  return n;
end;
$$;

create or replace function ops.ncaab_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d date := et::date;
  t time := et::time;
  slot text := to_char(date_trunc('hour', et) + interval '30 min' * floor(extract(minute from et) / 30), 'HH24:MI');
  pat text; rid bigint; msg text := ''; m text;
begin
  if t between '08:00' and '09:45'
     and exists (select 1 from ncaab_games where game_date = d and status not in ('STATUS_POSTPONED', 'STATUS_CANCELED'))
     and not exists (select 1 from ncaab_predictions where game_date = d)
     and not exists (select 1 from ops.ncaab_dispatches where et_date = d and reason = 'predict ' || slot) then
    select decrypted_secret into pat from vault.decrypted_secrets where name = 'github_lines_pat';
    if pat is null then
      raise warning 'ops.ncaab_tick: Vault secret github_lines_pat missing';
    else
      rid := net.http_post(
        url := 'https://api.github.com/repos/jbl2027/nba-prop-model/actions/workflows/ncaab_model.yml/dispatches',
        body := jsonb_build_object('ref', 'main'),
        headers := jsonb_build_object('Authorization', 'Bearer ' || pat, 'Accept', 'application/vnd.github+json',
                                      'X-GitHub-Api-Version', '2022-11-28', 'Content-Type', 'application/json',
                                      'User-Agent', 'nbaprops-ncaab-scheduler'),
        timeout_milliseconds := 10000);
      insert into ops.ncaab_dispatches values (d, 'predict ' || slot, p_now, rid) on conflict do nothing;
      msg := msg || 'dispatched predict; ';
    end if;
  end if;
  if t between '10:05' and '13:00' and exists (select 1 from ncaab_predictions where game_date = d) then
    foreach m in array array['am', 'open'] loop
      if not exists (select 1 from ops.ncaab_paper_runs where run_date = d and mode = m) then
        msg := msg || format('%s logged %s for %s; ', m, ops.ncaab_paper_log(d, p_now, m), d);
      end if;
    end loop;
  end if;
  if t >= '03:00' and exists (select 1 from ncaab_paper_bets where game_date = d - 1 and closed_utc is null) then
    msg := msg || format('closed %s for %s', ops.ncaab_paper_close(d - 1), d - 1);
  end if;
  delete from ops.ncaab_dispatches where et_date < d - 30;
  return msg;
end;
$$;
revoke all on function ops.ncaab_lines_at(date, timestamptz, text), ops.ncaab_paper_log(date, timestamptz, text),
  ops.ncaab_paper_close(date), ops.ncaab_tick(timestamptz) from public, anon, authenticated;

-- ---------------------------------------------------------------- 2. team ratings
create table if not exists public.ncaab_team_ratings (
  season   int not null,
  as_of    date not null,                     -- ratings from games before this date
  team_id  text not null,
  adj_o    real,                              -- points scored per 100 possessions vs an average D1 defense
  adj_d    real,                              -- points allowed per 100 possessions vs an average D1 offense
  tempo    real,                              -- possessions per 40 minutes vs an average opponent
  net      real,                              -- adj_o - adj_d
  games    int, wins int, losses int,         -- D1 v D1 games
  version  text,
  primary key (season, as_of, team_id)
);
alter table public.ncaab_team_ratings enable row level security;
revoke all on public.ncaab_team_ratings from public, anon, authenticated;
grant all on public.ncaab_team_ratings to service_role;

-- ---------------------------------------------------------------- 3. public views (site: /college-basketball)
-- Model line vs market line for today's and yesterday's D1 games. No picks, edges or records (user 2026-11-19: nothing
-- bettable is public until the paper tracking review). Views run as owner; they read the line tables directly.
create or replace view public.v_public_ncaab_games as
with d as (select (now() at time zone 'America/New_York')::date as today),
g as (
  select g.*, p.model_margin, p.model_total, p.created_utc as model_at
  from ncaab_predictions p join ncaab_games g on g.game_id = p.game_id, d
  where p.game_date between d.today - 1 and d.today
),
ev as (
  select e.propline_event_id, g.game_id, g.tip_utc, (x.espn_team_id = g.away_id) as flip
  from ncaab_events e join g on g.game_id = e.game_id
  left join ncaab_team_xwalk x on x.propline_name = e.home_team
),
l as (
  select distinct on (ev.game_id, l.book, l.market) ev.game_id, l.market, l.book,
         case when l.market = 'spread' and ev.flip then -l.line else l.line end as line, l.suspended
  from ncaab_lines l join ev on ev.propline_event_id = l.propline_event_id
  where l.market in ('spread', 'total') and l.line is not null and l.fetched_at < ev.tip_utc
    and l.book in ('betonlineag', 'betrivers', 'bovada', 'draftkings', 'fanatics', 'fanduel', 'pinnacle', 'thescorebet')
  order by ev.game_id, l.book, l.market, l.fetched_at desc
),
mk as (
  select game_id,
         percentile_cont(0.5) within group (order by line) filter (where market = 'spread') as market_spread,
         percentile_cont(0.5) within group (order by line) filter (where market = 'total') as market_total,
         count(distinct book) as books
  from l where not suspended group by game_id
)
select g.game_id, g.game_date, g.tip_utc, g.neutral_site, g.status, g.home_score, g.away_score,
       g.home_id, ht.display_name as home_name, ht.abbreviation as home_abbr,
       g.away_id, at.display_name as away_name, at.abbreviation as away_abbr,
       round((-g.model_margin)::numeric, 1) as model_spread,           -- home team's line, like a sportsbook line
       round(g.model_total::numeric, 1) as model_total,
       round(mk.market_spread::numeric, 1) as market_spread,           -- sportsbook median, latest before tip
       round(mk.market_total::numeric, 1) as market_total,
       mk.books, g.model_at
from g
left join mk on mk.game_id = g.game_id
left join ncaab_teams ht on ht.espn_team_id = g.home_id
left join ncaab_teams at on at.espn_team_id = g.away_id;

create or replace view public.v_public_ncaab_ratings as
with last as (select max(as_of) as as_of from ncaab_team_ratings where season = (select max(season) from ncaab_team_ratings))
select rank() over (order by r.net desc) as rank, r.team_id, t.display_name as team, t.abbreviation as abbr,
       round(r.adj_o::numeric, 1) as adj_o, round(r.adj_d::numeric, 1) as adj_d, round(r.net::numeric, 1) as net,
       round(r.tempo::numeric, 1) as tempo, r.wins, r.losses, r.games, r.as_of
from ncaab_team_ratings r join last on r.as_of = last.as_of
left join ncaab_teams t on t.espn_team_id = r.team_id;

revoke all on public.v_public_ncaab_games, public.v_public_ncaab_ratings from public;
grant select on public.v_public_ncaab_games, public.v_public_ncaab_ratings to anon, authenticated, service_role;

-- Dry run of the opener log for a past date (nothing written):
-- select market, count(*), count(distinct game_id) from ops.ncaab_lines_at(date '2026-11-18', now(), 'first') group by 1;
