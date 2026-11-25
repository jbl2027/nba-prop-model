-- 059: Fliff (2026-11-24, user). nbaprops/lines.py now collects Fliff's NBA props (same PropLine request, no extra quota).
-- Fliff is a SHOWN offer only until its prices have been reviewed: it is on the Edges board with its own EV, in the Alt 3PM
-- Ladder's book list, and in line shopping, but it is
--   * never part of the sportsbook consensus (v2 fair P in 007, closing consensus in 013 / 015, the alt 3PM main-line fair),
--   * never flagged (007 v2_elig, like Pinnacle), so the Edge Results / landing / public records are unchanged,
--   * never logged by the alt 3PM paper rules (036 sim, 047 r1).
-- The same edits are in 007, 013, 015, 036, 047 and 053 themselves; this file re-creates only the three functions, so
-- 036 / 047 need not be re-run (re-running 036 after 047 would put back the old alt3pm_tick).
-- Order: run 007 -> 010 -> 012 -> 013 -> 014 -> 015 -> 016 -> 027 -> 032 (the usual chain), then this file, then
-- select refresh_dashboard_store(current_date) ... see the chat. Re-runnable.

create or replace function ops.alt3pm_log(p_date date, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  n int;
begin
  insert into alt_3pm_plays (game_date, game_id, player_key, player_name, rung, book, kind, price, p_sim, ev, run_id,
                             line_fetched_at, logged_utc)
  select distinct on (x.game_id, x.player_key, x.rung)
         p_date, x.game_id, x.player_key, x.player_name, x.rung, x.book, x.kind, x.price, x.p_sim, x.ev, x.run_id,
         x.fetched_at, p_now
  from (
    select o.*, case when o.price > 0 then o.price / 100.0 else 100.0 / (-o.price) end as pay,
           o.p_sim * (case when o.price > 0 then o.price / 100.0 else 100.0 / (-o.price) end) - (1 - o.p_sim) as ev
    from (
      select a.game_id, a.player_key, p.player_name, p.run_id, a.book, a.kind, a.over_price as price, a.fetched_at,
             cast(round(a.line + 0.5) as int) as rung,
             case when cast(round(a.line + 0.5) as int) < d.sf_lo[5] then 1.0
                  when cast(round(a.line + 0.5) as int) >= d.sf_lo[5] + d.sf_n[5] then 0.0
                  else d.sf[d.sf_off[5] + cast(round(a.line + 0.5) as int) - d.sf_lo[5] + 1] / 10000.0 end as p_sim
      from (select distinct on (game_id, player_key) * from projections
            where game_date = p_date and run_kind = 'live' and mode = 'morning' and asof_utc < tip_utc
            order by game_id, player_key, asof_utc desc) p
      join projection_dists d on d.run_id = p.run_id and d.game_id = p.game_id and d.player_key = p.player_key
      join (select distinct on (game_id, book, player_key, kind, line) *
            from prop_alt_lines
            where market = 'fg3m' and player_key is not null and fetched_at <= p_now
              and game_id in (select game_id from projections where game_date = p_date)
            order by game_id, book, player_key, kind, line, fetched_at desc) a
        on a.game_id = p.game_id and a.player_key = p.player_key
      where p.tip_utc > p_now and p.p_play >= 0.9 and p.confidence <> 'low'
        and not a.suspended and a.book not in ('prizepicks', 'fliff') and a.over_price is not null and abs(a.over_price) <= 2000
    ) o
  ) x
  where x.ev >= 0.05
  order by x.game_id, x.player_key, x.rung, x.ev desc, x.book
  on conflict do nothing;
  get diagnostics n = row_count;
  return n;
end;
$$;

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

create or replace function public.alt3pm_ladder(p_date date default null)
returns table (game_id text, tip_utc timestamptz, matchup text, team text, player_key text, player_name text,
               rung int, best_book text, best_price int, n_books int, books jsonb, main_line real, main_over numeric,
               p_sim numeric, fair numeric, ev numeric, is_value boolean)
language sql stable
security definer
set search_path = public, ops, pg_catalog
as $$
with dd as (select coalesce(p_date, (now() at time zone 'America/New_York')::date) as d, now() as t),
p as (
  select distinct on (pr.game_id, pr.player_key) pr.game_id, pr.player_key, pr.player_name, pr.run_id, pr.tip_utc,
         pr.p_play, pr.confidence, pr.team,
         case when pr.is_home then pr.opp || ' @ ' || pr.team else pr.team || ' @ ' || pr.opp end as matchup
  from projections pr, dd
  where pr.game_date = dd.d and pr.run_kind = 'live' and pr.mode = 'morning' and pr.asof_utc < pr.tip_utc
  order by pr.game_id, pr.player_key, pr.asof_utc desc
), d as (
  select p.*, pd.sf_lo[5] as lo, pd.sf_n[5] as n, pd.sf_off[5] as off, pd.sf
  from p join projection_dists pd on pd.run_id = p.run_id and pd.game_id = p.game_id and pd.player_key = p.player_key, dd
  where p.tip_utc > dd.t and p.p_play >= 0.9 and p.confidence <> 'low'
), m as (                                   -- each sportsbook's latest main 3PM line
  select distinct on (l.game_id, l.player_key, l.book) l.game_id, l.player_key, l.book, l.line, l.over_price,
         l.under_price, l.suspended
  from prop_lines l, dd
  where l.market = 'fg3m' and l.player_key is not null and l.fetched_at <= dd.t
    and l.game_id in (select d.game_id from d)
  order by l.game_id, l.player_key, l.book, l.fetched_at desc
), mv as (
  select m.*, ops.amer_imp(m.over_price) / (ops.amer_imp(m.over_price) + ops.amer_imp(m.under_price)) as nv
  from m
  where not m.suspended and m.book not in ('prizepicks', 'underdog', 'fliff') and m.over_price is not null
    and m.under_price is not null and abs(m.over_price) <= 2000 and abs(m.under_price) <= 2000
), sh as (                                  -- logit shift: sim curve -> consensus no-vig at the main line
  select d.game_id, d.player_key,
         avg(ops.clogit(mv.nv)
             - ops.clogit(case when floor(mv.line) + 1 < d.lo then 1.0
                               when floor(mv.line) + 1 >= d.lo + d.n then 0.0
                               else d.sf[d.off + (floor(mv.line) + 1)::int - d.lo + 1] / 10000.0 end)) as delta,
         mode() within group (order by mv.line) as main_line
  from d join mv on mv.game_id = d.game_id and mv.player_key = d.player_key
  group by d.game_id, d.player_key
), mo as (                                  -- consensus no-vig over at the most common main line
  select sh.game_id, sh.player_key, avg(mv.nv) as main_over
  from sh join mv on mv.game_id = sh.game_id and mv.player_key = sh.player_key and mv.line = sh.main_line
  group by sh.game_id, sh.player_key
), a as (                                   -- each alt offer's latest price
  select distinct on (x.game_id, x.book, x.player_key, x.kind, x.line) x.game_id, x.book, x.player_key, x.kind,
         x.line, x.over_price, x.suspended
  from prop_alt_lines x, dd
  where x.market = 'fg3m' and x.player_key is not null and x.fetched_at <= dd.t
    and x.game_id in (select d.game_id from d)
  order by x.game_id, x.book, x.player_key, x.kind, x.line, x.fetched_at desc
), o as (                                   -- best price per book + rung (a book may list a rung as milestone and alternate)
  select a.game_id, a.player_key, a.book, cast(round(a.line + 0.5) as int) as rung, max(a.over_price)::int as price
  from a
  where not a.suspended and a.book not in ('prizepicks', 'underdog') and a.over_price is not null
    and abs(a.over_price) <= 2000
  group by a.game_id, a.player_key, a.book, cast(round(a.line + 0.5) as int)
), r as (
  select o.game_id, o.player_key, o.rung, count(*)::int as n_books,
         jsonb_agg(jsonb_build_object('book', o.book, 'price', o.price) order by o.price desc, o.book) as books,
         (array_agg(o.book order by o.price desc, o.book))[1] as best_book, max(o.price) as best_price
  from o group by o.game_id, o.player_key, o.rung
), f as (
  select r.*, d.player_name, d.tip_utc, d.matchup, d.team, sh.main_line, mo.main_over,
         (case when r.rung < d.lo then 1.0 when r.rung >= d.lo + d.n then 0.0
               else d.sf[d.off + r.rung - d.lo + 1] / 10000.0 end)::numeric as p_sim,
         sh.delta
  from r
  join d on d.game_id = r.game_id and d.player_key = r.player_key
  join sh on sh.game_id = r.game_id and sh.player_key = r.player_key
  left join mo on mo.game_id = r.game_id and mo.player_key = r.player_key
)
select f.game_id, f.tip_utc, f.matchup, f.team, f.player_key, f.player_name, f.rung, f.best_book, f.best_price,
       f.n_books, f.books, f.main_line, round(f.main_over, 4), round(f.p_sim, 4), round(q.fair::numeric, 4),
       round(q.ev::numeric, 4),
       (f.n_books >= 2 and f.best_price <= 600 and q.ev >= 0)
from f
cross join lateral (
  select 1 / (1 + exp(-(ops.clogit(f.p_sim) + f.delta))) as fair) q0
cross join lateral (
  select q0.fair, q0.fair * (1 + case when f.best_price > 0 then f.best_price / 100.0 else 100.0 / -f.best_price end) - 1 as ev) q
order by f.tip_utc, f.player_name, f.rung
$$;
revoke all on function public.alt3pm_ladder(date) from public, anon;
grant execute on function public.alt3pm_ladder(date) to authenticated, service_role;
