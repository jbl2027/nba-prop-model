-- prop_edges_grouped: the Best Bets board with ONE row per player + game + market + side (v_edges has one row per
-- book offer). Run in the Supabase SQL editor after 007 (and again after any re-run of 007, which drops this view).
-- Creates views only (re-run sql/014 after this file); changes no existing object. anon gets SELECT, like v_edges; the view runs as its owner, as the
-- other dashboard views do, so the raw tables keep RLS with no policies.
--
-- Side = v_edges.model_side for that book's line (different books' lines can point to different sides).
-- Main row = the best offer, with every v_edges column of that offer unchanged (best_line / best_price / best_book
-- included, as v_edges computes them):
--   1. a real sportsbook beats PrizePicks / Underdog (their +100 prices are placeholders); DFS-only props still show
--   2. not suspended beats suspended
--   3. OVER: lowest line; UNDER: highest line
--   4. better price for the side (-118 beats -121), then book name
-- book_count = offers for the prop; offers = every offer as JSON, strongest first:
--   {book, line, price (that side's American odds), edge (projection - line), edge_pct (edge / line x 100),
--    strength (edge_ratio: edge / flag threshold, 1 = flag), suspended,
--    edge_type ('probability' | 'projection'), prob_edge (model P(side) - no-vig P(side), 0-1; null on projection edges),
--    model_p (our blended P of the side, 0-1), no_vig (that book's no-vig P of the side, 0-1)}   (M8 fields: 2026-11-08)
-- On probability edges `edge` / `edge_pct` are still the projection gap: show prob_edge / model_p / no_vig instead.
-- ev / break_even (2026-11-10): expected return per 1 unit at that offer's price, from our probability of the side
-- (push = stake back): P(win) x (decimal - 1) - P(lose); break_even = 1 / decimal. The SAME math for every book
-- (prob_edge compares sportsbooks to their no-vig price but PrizePicks to its -119 break-even, so it can't rank books).
-- Shown next to the edge for reference; ordering stays by edge strength (user 2026-11-10: the main row should show the
-- best line, e.g. under 31.5 over 30.5). Null on projection edges.

drop view if exists prop_edges_grouped;
drop view if exists edges_grouped_live;

-- edges_grouped_live computes; prop_edges_grouped (dashboard) selects from it until sql/014 points it at a stored table.
create view edges_grouped_live as
with o as not materialized (
  select v.*,
         case v.model_side when 'over' then v.over_price when 'under' then v.under_price end as side_price,
         v.book in ('prizepicks', 'underdog')                                                 as is_dfs
  from v_edges v
),
o2 as not materialized (
  select o.*,
         case o.model_side when 'over' then o.model_p_over when 'under' then o.model_p_under end   as side_p,
         case when o.side_price is null then null when o.side_price < 0 then 1 + 100.0 / (-o.side_price)
              else 1 + o.side_price / 100.0 end                                                    as side_dec
  from o
),
oe as not materialized (
  select o2.*,
         case when o2.edge_type = 'probability' and o2.side_p is not null and o2.side_dec is not null
              then o2.side_p * (o2.side_dec - 1) - (1 - o2.side_p - coalesce(o2.model_p_push, 0)) end   as ev,
         case when o2.side_dec is not null then 1.0 / o2.side_dec end                              as break_even
  from o2
),
g as (
  select o.game_id, o.player_key, o.market, o.model_side,
         count(*)                as book_count,
         bool_or(not o.is_dfs)   as has_book,
         jsonb_agg(jsonb_build_object(
           'book', o.book, 'line', o.line, 'price', o.side_price, 'edge', o.proj_minus_line,
           'edge_pct', round((100 * o.proj_minus_line / nullif(o.line, 0))::numeric, 1),
           'strength', o.edge_ratio, 'suspended', o.suspended,
           'edge_type', o.edge_type, 'prob_edge', o.prob_edge,
           'model_p', case o.model_side when 'over' then o.model_p_over when 'under' then o.model_p_under end,
           'no_vig', case o.model_side when 'over' then o.no_vig_over when 'under' then o.no_vig_under end,
           'ev', round(o.ev::numeric, 4), 'break_even', round(o.break_even::numeric, 4))
           order by o.edge_ratio desc nulls last, o.ev desc nulls last, o.book) as offers
  from oe o
  group by o.game_id, o.player_key, o.market, o.model_side
),
r as (
  select o.*, g.book_count, g.offers,
         row_number() over (
           partition by o.game_id, o.player_key, o.market, o.model_side
           order by coalesce(o.best_play, false) desc,                        -- v2: a best-play offer leads, then
                    (o.is_dfs and g.has_book), o.suspended, (o.edge_rule = 'v2' and not o.flagged),   -- a flagged offer
                    o.edge_ratio desc nulls last, o.ev desc nulls last,                              -- (never Pinnacle) leads
                    case o.model_side when 'under' then -o.line else o.line end,
                    case when o.side_price is null then null when o.side_price < 0 then 1 + 100.0 / (-o.side_price)
                         else 1 + o.side_price / 100.0 end desc nulls last,
                    o.book) as rn
  from oe o
  join g on g.game_id = o.game_id and g.player_key = o.player_key and g.market = o.market
        and g.model_side is not distinct from o.model_side
)
select r.game_date, r.game_id, r.tip_utc, r.matchup, r.team, r.opponent, r.player_key, r.player_name, r.market, r.stat,
       r.book, r.line, r.over_price, r.under_price, r.suspended, r.line_fetched_at, r.line_is_closing,
       r.no_vig_over, r.no_vig_under, r.projection, r.proj_minus_line, r.model_side, r.model_p_over, r.model_p_under,
       r.model_p_push, r.prob_edge, r.edge_type, r.edge_ratio, r.flagged, r.best_line, r.best_price, r.best_book,
       r.confidence, r.p_play, r.injury_status, r.projection_version, r.projected_at, r.model_version,
       r.book_count, r.offers, round(r.ev::numeric, 4) as ev, round(r.break_even::numeric, 4) as break_even,
       r.edge_rule, r.best_play, r.rule_ev   -- sql/042 (v2 dates: best_play = highlighted best play)
from r
where r.rn = 1;
create view prop_edges_grouped as select * from edges_grouped_live;

revoke all on edges_grouped_live from anon, authenticated;
grant select on prop_edges_grouped to anon;
