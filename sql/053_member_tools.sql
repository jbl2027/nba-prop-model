-- 053: member Tools (2026-11-20, user): Tools -> Fair Odds Calculator and Alt 3PM Ladder (all signed-in members), plus the
-- tracked R1 alt 3PM plays for the admin Tracker's "Alt 3PM" toggle. Read-only; nothing here changes flags or records.
--   v_edge_rule_params      the v2 edge rule's live parameters (sql/042), so the calculator's "our probability" at any line
--                           is the same math as the Edges board (edge tier). Authenticated only.
--   alt3pm_ladder(date)     every sportsbook 3PM alt rung right now for players who haven't tipped: best price + book, every
--                           book's price, fair P(k+) by sql/047's R1 math (morning main-line consensus no-vig carried to the
--                           rung by a logit shift of the morning sim curve), EV, is_value (R1: EV >= 0, price <= +600, 2+
--                           books). Same player filter as R1 (P(play) >= 0.9, not low confidence). Authenticated only.
--   alt3pm_tracked(date)    R1 plays logged at ~10:30 ET (sql/047, the paper record) with grading / CLV. Authenticated only
--                           (the Tracker page itself is admin-only).
-- Re-runnable. Needs 042 and 047.

-- ------------------------------------------------------------------ 1. v2 parameters
create or replace view public.v_edge_rule_params as
select c.c_fit, c.edge_shrink, c.edge_ev_min, c.best_shrink, c.best_ev_min, c.live_from,
       (select jsonb_object_agg(market, center) from edge_rule_centers) as centers
from edge_rule_config c where c.id = 1;
revoke all on public.v_edge_rule_params from public, anon;
grant select on public.v_edge_rule_params to authenticated, service_role;

-- ------------------------------------------------------------------ 2. alt 3PM ladder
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

-- ------------------------------------------------------------------ 3. tracked R1 plays (the paper record)
create or replace function public.alt3pm_tracked(p_date date)
returns table (game_date date, game_id text, tip_utc timestamptz, matchup text, player_key text, player_name text,
               rung int, book text, kind text, price int, fair numeric, ev numeric, logged_utc timestamptz,
               close_price int, clv_implied numeric, actual int, result text, profit numeric)
language sql stable
security definer
set search_path = public, ops, pg_catalog
as $$
select v.game_date, v.game_id, pr.tip_utc, pr.matchup, v.player_key, v.player_name, v.rung, v.book, v.kind, v.price,
       round((v.ev + 1) / (1 + case when v.price > 0 then v.price / 100.0 else 100.0 / -v.price end), 4) as fair,
       round(v.ev, 4), v.logged_utc, v.close_price, round(v.clv_implied, 4), v.actual::int, v.result, round(v.profit, 4)
from v_alt_3pm_plays v
left join lateral (
  select p.tip_utc, case when p.is_home then p.opp || ' @ ' || p.team else p.team || ' @ ' || p.opp end as matchup
  from projections p where p.game_id = v.game_id and p.player_key = v.player_key and p.run_kind = 'live'
  order by p.asof_utc desc limit 1) pr on true
where v.game_date = p_date and v.rule = 'r1'
order by pr.tip_utc, v.player_name, v.rung
$$;
revoke all on function public.alt3pm_tracked(date) from public, anon;
grant execute on function public.alt3pm_tracked(date) to authenticated, service_role;

-- Checks:
--   select * from v_edge_rule_params;
--   select count(*), count(*) filter (where is_value) from alt3pm_ladder();
--   select * from alt3pm_tracked(date '2026-11-19');
