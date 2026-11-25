-- 047: second alt 3PM paper-tracking rule "r1" next to sql/036's sim rule (2026-11-19, user; research
-- reports/alt3pm_strategy_2026_11.md). Paper bets only: nothing on the site or in posts.
--   r1: for each player + rung, take the best sportsbook price (2+ books offering that rung). Fair P(k+) = the morning
--       sportsbook consensus no-vig at the MAIN 3PM line, carried to rung k by a logit shift of the morning sim curve
--       (only the sim's shape is used). Bet when fair x decimal - 1 >= 0 and price <= +600.
--   Logged once a day 10:30-13:00 ET by ops.alt3pm_tick (same as the sim rule); CLV + grading unchanged (v_alt_3pm_plays,
--   column `rule`: 'sim' = sql/036, 'r1' = this). Re-runnable. Needs 036.

alter table public.alt_3pm_plays add column if not exists rule text not null default 'sim';
alter table public.alt_3pm_plays add column if not exists main_fair numeric;
alter table public.alt_3pm_plays drop constraint if exists alt_3pm_plays_pkey;
alter table public.alt_3pm_plays add primary key (game_date, game_id, player_key, rung, rule);

create or replace function ops.clogit(x numeric)
returns double precision language sql immutable as $$
  select ln(least(greatest(x, 0.005), 0.995)::float8 / (1 - least(greatest(x, 0.005), 0.995)::float8))
$$;

create or replace function ops.amer_imp(p numeric)
returns numeric language sql immutable as $$
  select case when p < 0 then -p / (100 - p) else 100 / (p + 100) end
$$;

-- every r1 candidate for a date as of p_now (also usable as a dry run on past dates)
create or replace function ops.alt3pm_r1_offers(p_date date, p_now timestamptz default now())
returns table (game_id text, player_key text, player_name text, rung int, book text, kind text, price int,
               p_sim numeric, main_fair numeric, ev numeric, run_id text, fetched_at timestamptz, n_books int)
language sql stable
set search_path = public, ops, pg_catalog
as $$
with p as (
  select distinct on (pr.game_id, pr.player_key) pr.game_id, pr.player_key, pr.player_name, pr.run_id, pr.tip_utc,
         pr.p_play, pr.confidence
  from projections pr
  where pr.game_date = p_date and pr.run_kind = 'live' and pr.mode = 'morning' and pr.asof_utc < pr.tip_utc
  order by pr.game_id, pr.player_key, pr.asof_utc desc
), d as (
  select p.*, pd.sf_lo[5] as lo, pd.sf_n[5] as n, pd.sf_off[5] as off, pd.sf
  from p join projection_dists pd on pd.run_id = p.run_id and pd.game_id = p.game_id and pd.player_key = p.player_key
  where p.tip_utc > p_now and p.p_play >= 0.9 and p.confidence <> 'low'
), m as (                                   -- each sportsbook's latest main 3PM line
  select distinct on (l.game_id, l.player_key, l.book) l.game_id, l.player_key, l.book, l.line, l.over_price,
         l.under_price, l.suspended
  from prop_lines l
  where l.market = 'fg3m' and l.player_key is not null and l.fetched_at <= p_now
    and l.game_id in (select d.game_id from d)
  order by l.game_id, l.player_key, l.book, l.fetched_at desc
), sh as (                                  -- logit shift: sim curve -> consensus no-vig at the main line
  select d.game_id, d.player_key,
         avg(clogit(amer_imp(m.over_price) / (amer_imp(m.over_price) + amer_imp(m.under_price)))
             - clogit(case when floor(m.line) + 1 < d.lo then 1.0
                           when floor(m.line) + 1 >= d.lo + d.n then 0.0
                           else d.sf[d.off + (floor(m.line) + 1)::int - d.lo + 1] / 10000.0 end)) as delta
  from d join m on m.game_id = d.game_id and m.player_key = d.player_key
  where not m.suspended and m.book not in ('prizepicks', 'underdog', 'fliff') and m.over_price is not null
    and m.under_price is not null and abs(m.over_price) <= 2000 and abs(m.under_price) <= 2000
  group by d.game_id, d.player_key
), a as (                                   -- each alt offer's latest price
  select distinct on (x.game_id, x.book, x.player_key, x.kind, x.line) x.game_id, x.book, x.player_key, x.kind,
         x.line, x.over_price, x.suspended, x.fetched_at
  from prop_alt_lines x
  where x.market = 'fg3m' and x.player_key is not null and x.fetched_at <= p_now
    and x.game_id in (select d.game_id from d)
  order by x.game_id, x.book, x.player_key, x.kind, x.line, x.fetched_at desc
), o as (
  select a.game_id, a.player_key, a.book, a.kind, a.over_price::int as price, a.fetched_at,
         cast(round(a.line + 0.5) as int) as rung
  from a
  where not a.suspended and a.book not in ('prizepicks', 'underdog', 'fliff') and a.over_price is not null
    and abs(a.over_price) <= 2000
), nb as (                                  -- number of books offering each player + rung
  select o.game_id, o.player_key, o.rung, count(distinct o.book) as n_books
  from o group by o.game_id, o.player_key, o.rung
), best as (                                -- best price per player + rung
  select distinct on (o.game_id, o.player_key, o.rung) o.*, nb.n_books
  from o join nb on nb.game_id = o.game_id and nb.player_key = o.player_key and nb.rung = o.rung
  order by o.game_id, o.player_key, o.rung, o.price desc, o.book
), f as (
  select b.*, d.player_name, d.run_id,
         case when b.rung < d.lo then 1.0 when b.rung >= d.lo + d.n then 0.0
              else d.sf[d.off + b.rung - d.lo + 1] / 10000.0 end as p_sim,
         sh.delta
  from best b
  join d on d.game_id = b.game_id and d.player_key = b.player_key
  join sh on sh.game_id = b.game_id and sh.player_key = b.player_key
)
select f.game_id, f.player_key, f.player_name, f.rung, f.book, f.kind, f.price, f.p_sim,
       q.fair::numeric, (q.fair * (1 + case when f.price > 0 then f.price / 100.0 else 100.0 / -f.price end) - 1)::numeric,
       f.run_id, f.fetched_at, f.n_books::int
from f
cross join lateral (select 1 / (1 + exp(-(clogit(f.p_sim) + f.delta))) as fair) q
where f.n_books >= 2 and f.price <= 600
  and q.fair * (1 + case when f.price > 0 then f.price / 100.0 else 100.0 / -f.price end) - 1 >= 0
$$;

create or replace function ops.alt3pm_log_r1(p_date date, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  n int;
begin
  insert into alt_3pm_plays (game_date, game_id, player_key, player_name, rung, book, kind, price, p_sim, ev, run_id,
                             line_fetched_at, logged_utc, rule, main_fair)
  select p_date, r.game_id, r.player_key, r.player_name, r.rung, r.book, r.kind, r.price, r.p_sim, r.ev, r.run_id,
         r.fetched_at, p_now, 'r1', r.main_fair
  from ops.alt3pm_r1_offers(p_date, p_now) r
  on conflict do nothing;
  get diagnostics n = row_count;
  return n;
end;
$$;

-- tick: each rule logs once a day 10:30-13:00 ET; closes yesterday's plays (both rules) from 03:00 ET
create or replace function ops.alt3pm_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d  date := et::date;
  msg text := '';
begin
  if et::time between time '10:30' and time '13:00'
     and exists (select 1 from projections where game_date = d and run_kind = 'live' and mode = 'morning') then
    if not exists (select 1 from alt_3pm_plays where game_date = d and rule = 'sim') then
      msg := msg || format('sim logged %s for %s; ', ops.alt3pm_log(d, p_now), d);
    end if;
    if not exists (select 1 from alt_3pm_plays where game_date = d and rule = 'r1') then
      msg := msg || format('r1 logged %s for %s; ', ops.alt3pm_log_r1(d, p_now), d);
    end if;
  end if;
  if et::time >= time '03:00' and exists (select 1 from alt_3pm_plays where game_date = d - 1 and close_price is null) then
    msg := msg || format('closed %s for %s', ops.alt3pm_close(d - 1), d - 1);
  end if;
  return msg;
end;
$$;
revoke all on function ops.alt3pm_r1_offers(date, timestamptz), ops.alt3pm_log_r1(date, timestamptz),
  ops.alt3pm_tick(timestamptz) from public, anon, authenticated;

-- the view picks up the new columns (t.*): recreate
drop view if exists public.v_alt_3pm_plays;
create view public.v_alt_3pm_plays as
select t.*, g.fg3m as actual,
       case when g.fg3m is null then null when g.fg3m >= t.rung then 'win' else 'loss' end as result,
       case when g.fg3m is null then null when g.fg3m >= t.rung
            then (case when t.price > 0 then t.price / 100.0 else 100.0 / (-t.price) end) else -1.0 end as profit,
       case when t.close_price is null then null
            else (case when t.close_price < 0 then -t.close_price / (100.0 - t.close_price) else 100.0 / (t.close_price + 100.0) end)
               - (case when t.price < 0 then -t.price / (100.0 - t.price) else 100.0 / (t.price + 100.0) end) end as clv_implied
from alt_3pm_plays t
left join lateral (
  select pg.fg3m from player_games pg
  where pg.game_id = t.game_id and not pg.did_not_play and coalesce(pg.min, 0) > 0 and not pg.dq_flag
    and (pg.nba_player_id::text = t.player_key or 'e:' || pg.espn_player_id = t.player_key)
  limit 1) g on true;
revoke all on public.v_alt_3pm_plays from public, anon, authenticated;
grant select on public.v_alt_3pm_plays to service_role;

-- Check-in query (per rule):
-- select rule, count(*) as bets, count(*) filter (where result = 'win') as wins, round(sum(profit), 1) as units,
--        round(100 * avg(profit), 1) as roi_pct, round(100 * avg(clv_implied), 2) as avg_clv_pp,
--        round(100.0 * count(*) filter (where clv_implied > 0) / nullif(count(*) filter (where clv_implied <> 0), 0), 1) as moved_our_way_pct
-- from v_alt_3pm_plays where result is not null group by rule order by rule;

-- Dry run (nothing is written): what r1 would have logged at 10:30 ET on recent days. Research counts: 11/13 18,
-- 11/14 12, 11/15 17, 11/16 26, 11/17 10 (at the morning as-of, so expect close, not identical).
select d::date as day, (select count(*) from ops.alt3pm_r1_offers(d::date, (d::date + time '15:30') at time zone 'UTC')) as r1_plays
from generate_series(date '2026-11-13', date '2026-11-17', interval '1 day') d;
