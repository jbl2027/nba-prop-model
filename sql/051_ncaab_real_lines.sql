-- 051: NCAAB real lines (2026-11-19, user: "TOL -7.3, is that a real line?"). The cross-book median averaged the two middle
-- books with an even count (-7 and -7.5 -> -7.25). Now:
--   * market_spread / market_total shown = a real line (percentile_disc: the middle book's own number);
--   * the Value decision still uses the continuous middle (same as the backtest / rule fit), kept internally;
--   * each Value side shows the BEST real line for that side + book + price (what a member would bet);
--   * the paper log (048/049) records that best line, its book and its real price instead of the median at -110.
-- Re-runnable. Needs 050.

alter table public.ncaab_paper_bets add column if not exists book text;

-- the grading view expands b.*: recreate it so it carries `book`
drop view if exists public.v_ncaab_paper;
create view public.v_ncaab_paper as
select b.*, g.home_score, g.away_score,
       case when g.home_score is null or g.status <> 'STATUS_FINAL' then null
            when b.market = 'spread' then sign((g.home_score - g.away_score + b.line) * (case when b.side = 'home' then 1 else -1 end))
            when b.market = 'total' then sign((g.home_score + g.away_score - b.line) * (case when b.side = 'over' then 1 else -1 end))
            else sign((g.home_score - g.away_score) * (case when b.side = 'home' then 1 else -1 end)) end as outcome,  -- 1 win, -1 loss, 0 push
       case when g.home_score is null or g.status <> 'STATUS_FINAL' then null
            when (case when b.market = 'spread' then (g.home_score - g.away_score + b.line) * (case when b.side = 'home' then 1 else -1 end)
                       when b.market = 'total' then (g.home_score + g.away_score - b.line) * (case when b.side = 'over' then 1 else -1 end)
                       else (g.home_score - g.away_score) * (case when b.side = 'home' then 1 else -1 end) end) > 0
              then (case when b.price > 0 then b.price / 100.0 else 100.0 / -b.price end)
            when (case when b.market = 'spread' then (g.home_score - g.away_score + b.line)
                       when b.market = 'total' then (g.home_score + g.away_score - b.line) else 1 end) = 0 then 0.0
            else -1.0 end as profit,
       case when b.market = 'spread' and b.close_line is not null
              then (b.line - b.close_line) * (case when b.side = 'home' then 1 else -1 end)
            when b.market = 'total' and b.close_line is not null
              then (b.close_line - b.line) * (case when b.side = 'over' then 1 else -1 end) end as clv_points,
       case when b.market = 'ml' and b.close_nv is not null
              then (case when b.side = 'home' then b.close_nv else 1 - b.close_nv end)
                   - (case when b.price < 0 then -b.price / (100.0 - b.price) else 100.0 / (b.price + 100) end) end as clv_prob
from ncaab_paper_bets b
join ncaab_games g on g.game_id = b.game_id;
revoke all on public.v_ncaab_paper from public, anon, authenticated;
grant select on public.v_ncaab_paper to service_role;

drop view if exists public.v_ncaab_board;
drop view if exists public.v_public_ncaab_games;

create view public.v_public_ncaab_games as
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
  select distinct on (ev.game_id, l.book, l.market) ev.game_id, l.market, l.book, l.suspended,
         case when l.market = 'spread' and ev.flip then -l.line else l.line end as line,
         case when ev.flip then l.price_b else l.price_a end as pa_,     -- spread: home price; total: over price
         case when ev.flip then l.price_a else l.price_b end as pb_,     -- spread: away price; total: under price
         ev.flip
  from ncaab_lines l join ev on ev.propline_event_id = l.propline_event_id
  where l.market in ('spread', 'total') and l.line is not null and l.fetched_at < ev.tip_utc
    and l.book in ('betonlineag', 'betrivers', 'bovada', 'draftkings', 'fanatics', 'fanduel', 'pinnacle', 'thescorebet')
  order by ev.game_id, l.book, l.market, l.fetched_at desc
),
l2 as (   -- totals: price_a / price_b are over / under, never flipped
  select game_id, market, book, line, suspended,
         case when market = 'total' and flip then pb_ else pa_ end as p_home_over,
         case when market = 'total' and flip then pa_ else pb_ end as p_away_under
  from l where not suspended
),
mk as (
  select game_id,
         percentile_cont(0.5) within group (order by line) filter (where market = 'spread') as mid_spread,
         percentile_disc(0.5) within group (order by line) filter (where market = 'spread') as market_spread,
         percentile_cont(0.5) within group (order by line) filter (where market = 'total') as mid_total,
         percentile_disc(0.5) within group (order by line) filter (where market = 'total') as market_total,
         count(distinct book) as books
  from l2 group by game_id
),
bh as (select distinct on (game_id) game_id, line, book, p_home_over as price from l2 where market = 'spread'
       order by game_id, line desc, p_home_over desc nulls last, book),            -- home: the most points / least laid
ba as (select distinct on (game_id) game_id, line, book, p_away_under as price from l2 where market = 'spread'
       order by game_id, line asc, p_away_under desc nulls last, book),            -- away: lowest home line = most for away
bo as (select distinct on (game_id) game_id, line, book, p_home_over as price from l2 where market = 'total'
       order by game_id, line asc, p_home_over desc nulls last, book),             -- over: lowest total
bu as (select distinct on (game_id) game_id, line, book, p_away_under as price from l2 where market = 'total'
       order by game_id, line desc, p_away_under desc nulls last, book)            -- under: highest total
select g.game_id, g.game_date, g.tip_utc, g.neutral_site, g.status, g.home_score, g.away_score,
       g.home_id, ht.display_name as home_name, ht.abbreviation as home_abbr,
       g.away_id, at.display_name as away_name, at.abbreviation as away_abbr,
       round((-g.model_margin)::numeric, 1) as model_spread,
       round(g.model_total::numeric, 1) as model_total,
       mk.market_spread::numeric as market_spread,                    -- a real line (the middle book's number)
       mk.market_total::numeric as market_total,
       mk.books, g.model_at,
       mk.mid_spread, mk.mid_total,                                  -- continuous middle: the Value rule's input
       bh.line::numeric as best_home_line, bh.book as best_home_book, bh.price as best_home_price,
       ba.line::numeric as best_away_line, ba.book as best_away_book, ba.price as best_away_price,
       bo.line::numeric as best_over_line, bo.book as best_over_book, bo.price as best_over_price,
       bu.line::numeric as best_under_line, bu.book as best_under_book, bu.price as best_under_price
from g
left join mk on mk.game_id = g.game_id
left join bh on bh.game_id = g.game_id left join ba on ba.game_id = g.game_id
left join bo on bo.game_id = g.game_id left join bu on bu.game_id = g.game_id
left join ncaab_teams ht on ht.espn_team_id = g.home_id
left join ncaab_teams at on at.espn_team_id = g.away_id;

create view public.v_ncaab_board as
with cs as (select * from ncaab_rule_config where market = 'spread'),
ct as (select * from ncaab_rule_config where market = 'total'),
b as (
  select g.*,
         cs.a + cs.w * (g.mid_spread - g.model_spread) as spread_edge,      -- expected home margin vs the home line
         ct.a + ct.w * (g.model_total - g.mid_total) as total_edge,
         cs.sd as s_sd, cs.ev_min as s_min, ct.sd as t_sd, ct.ev_min as t_min
  from v_public_ncaab_games g cross join cs cross join ct
),
p as (
  select b.*, public.ncaab_norm_cdf(abs(b.spread_edge) / b.s_sd) as spread_p, public.ncaab_norm_cdf(abs(b.total_edge) / b.t_sd) as total_p
  from b
),
v as (
  select p.*,
         case when p.mid_spread is not null and p.spread_p * (1 + 100.0 / 110) - 1 >= p.s_min
              then (case when p.spread_edge > 0 then 'home' else 'away' end) end as spread_value,
         case when p.mid_total is not null and p.total_p * (1 + 100.0 / 110) - 1 >= p.t_min
              then (case when p.total_edge > 0 then 'over' else 'under' end) end as total_value
  from p
)
select v.game_id, v.game_date, v.tip_utc, v.neutral_site, v.status, v.home_score, v.away_score,
       v.home_id, v.home_name, v.home_abbr, v.away_id, v.away_name, v.away_abbr,
       v.model_spread, v.model_total, v.market_spread, v.market_total, v.books, v.model_at,
       round(v.spread_edge::numeric, 2) as spread_edge,
       round((v.spread_p * (1 + 100.0 / 110) - 1)::numeric, 4) as spread_ev,
       v.spread_value,
       round(v.total_edge::numeric, 2) as total_edge,
       round((v.total_p * (1 + 100.0 / 110) - 1)::numeric, 4) as total_ev,
       v.total_value,
       -- the line to bet for the Value side: from the bettor's side (away = minus the home line), book, price
       case v.spread_value when 'home' then v.best_home_line when 'away' then -v.best_away_line end as spread_value_line,
       case v.spread_value when 'home' then v.best_home_book when 'away' then v.best_away_book end as spread_value_book,
       case v.spread_value when 'home' then v.best_home_price when 'away' then v.best_away_price end as spread_value_price,
       case v.total_value when 'over' then v.best_over_line when 'under' then v.best_under_line end as total_value_line,
       case v.total_value when 'over' then v.best_over_book when 'under' then v.best_under_book end as total_value_book,
       case v.total_value when 'over' then v.best_over_price when 'under' then v.best_under_price end as total_value_price
from v;

revoke all on public.v_public_ncaab_games, public.v_ncaab_board from public, anon;
grant select on public.v_public_ncaab_games, public.v_ncaab_board to authenticated, service_role;

-- ---------------------------------------------------------------- paper log at the best real line + its price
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
    select pr.game_id, 'spread'::text as market, 'model'::text as rule, pr.model_margin as mv,
           -m.line as kv, cs.a + cs.w * (pr.model_margin + m.line) as edge, cs.sd, cs.ev_min, m.nb
    from pr join med m on m.game_id = pr.game_id and m.market = 'spread' cross join cs
  ),
  tt as (
    select pr.game_id, 'total'::text, 'model'::text, pr.model_total, m.line,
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
  st3 as (    -- the best real line for our side across books, with that book's price for our side
    select st2.*, bl.line, bl.book, bl.price
    from st2
    cross join lateral (
      select ln.line, ln.book, (case when st2.side in ('home', 'over') then ln.ph else ln.pa end) as price
      from ln where ln.game_id = st2.game_id and ln.market = st2.market and ln.line is not null
        and (case when st2.side in ('home', 'over') then ln.ph else ln.pa end) is not null
      order by case st2.side when 'home' then -ln.line when 'away' then ln.line when 'over' then ln.line else -ln.line end,
               (case when st2.side in ('home', 'over') then ln.ph else ln.pa end) desc, ln.book
      limit 1) bl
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
    select game_id, market, rule || sfx as rule, side, line, price, book, mv, kv, edge, p, ev, nb from st3 where ev >= ev_min
    union all
    select game_id, 'ml', (case when rmkt = 'ml_model' then 'model' else 'mismatch' end) || sfx,
           case when evh >= eva then 'home' else 'away' end, null, case when evh >= eva then ph else pa end, null,
           model_margin, kv, fair, case when evh >= eva then ph_p else 1 - ph_p end, greatest(evh, eva), nb
    from ml3 where greatest(evh, eva) >= ev_min
  )
  insert into ncaab_paper_bets (game_date, game_id, market, rule, side, line, price, book, model_value, market_value, edge,
                                p, ev, n_books, logged_utc)
  select p_date, game_id, market, rule, side, line, price, book, mv, kv, edge, p, ev, nb, p_now from allb
  on conflict do nothing;
  get diagnostics n = row_count;
  insert into ops.ncaab_paper_runs (run_date, logged_utc, n, mode) values (p_date, p_now, n, p_mode)
  on conflict (run_date, mode) do update set logged_utc = excluded.logged_utc, n = excluded.n;
  return n;
end;
$$;
revoke all on function ops.ncaab_paper_log(date, timestamptz, text) from public, anon, authenticated;
