-- Edge views for the dashboard: model projections / distributions vs collected prop lines (sql/004-005).
-- Run once in the Supabase SQL editor AFTER 001-005 and 008_distributions.sql (projection_dists; empty until
-- NBAPROPS_SIM is on, in which case the probability columns are null and every edge is a projection edge).
-- Idempotent: drops and recreates only the views defined here. Creates no tables, changes no existing object.
-- anon gets SELECT on the v_* views below only; the two building blocks (edge_pairs, edge_calc) are not granted.
--
-- Line semantics (nbaprops/lines.py): a (game, book, market, player) set of main lines is stored only when it
-- changes, so the line in force at time T = that key's rows at its latest fetched_at <= T. Snapshots in a game's
-- final 30 min store every line (is_closing); closing = the game's last closing snapshot before tip. A key missing
-- from that snapshot was pulled. If a key holds several lines at once, the main one is the line whose no-vig
-- price is closest to 50% (then the lower line).
-- Point in time: a flagged edge (v_edge_flags, v_clv, v_edge_results) uses only lines fetched at or before the
-- projection's as-of time. v_edges is the live board: the latest projection vs each book's line now.
-- Probabilities are conditional on playing (a prop on a player who does not play is void).

-- Dashboard views v_edges / v_line_movement / v_edge_flags / v_edge_summary are thin selects over *_live views, which
-- sql/014 points at stored tables (refreshed per game). Re-run 012, 013 and 014 after re-running this file.
-- The *_live views compute per game: filter them on game_id and only that game's rows are read (refresh path).
-- dependents from later files first (re-run them after this file: 010, 012, 013, 014, 015, 016, 027, 032)
drop view if exists v_public_prop_days;              -- sql/027 (built on v_public_daily_props)
drop materialized view if exists v_public_daily_props; -- sql/027 (built on v_edge_results_props)
drop materialized view if exists v_public_summary;   -- sql/016 (built on v_edge_results_props / v_clv_daily)
drop view if exists v_public_edge_results;           -- sql/016
drop view if exists prop_edges_grouped;   -- sql/012 (built on v_edges)
drop view if exists edges_grouped_live;
drop view if exists v_clv_by_book;   -- sql/013 (built on v_edge_flags)
drop view if exists clv_by_book_live;
drop view if exists v_clv_by_market;
drop view if exists clv_by_market_live;
drop view if exists v_clv_daily;
drop view if exists clv_daily_live;
drop view if exists v_clv_props;
drop view if exists clv_props_live;
drop view if exists v_clv_offers;
drop view if exists clv_offers_live;
drop view if exists clv_closing_main;
drop view if exists v_edge_summary;
drop view if exists edge_summary_live;
drop view if exists v_edge_results_props;   -- sql/015 (built on v_edge_results)
drop view if exists v_edge_results;
drop view if exists v_clv;
drop view if exists v_edge_flags;
drop view if exists edge_flags_live;
drop view if exists v_edges;
drop view if exists edges_live;
drop view if exists v_line_movement;
drop view if exists line_movement_live;
drop view if exists edge_calc;
drop view if exists edge_pairs;
drop view if exists v_edge_thresholds;

-- ---------------------------------------------------------------- flag thresholds (recommended; edit here)
-- probability edge: model P(side) - no-vig implied P(side) >= 5 pp (typical two-way vig is 4-5%, so a 5 pp edge
-- clears break-even with margin; PrizePicks: model P(side) - its break-even, the implied P of PRIZEPICKS_FAIR_ODDS,
-- since its picks have no vig to remove). projection edge (no distribution or no prices): |projection -
-- line| >= 0.25 residual SD of that stat (SD ~ 1.25 x the 2025-26 test MAE), about a 10 pp shift under a normal.
create view v_edge_thresholds as
select * from (values
  ('pts', 'PTS', 1.5, 0.05), ('reb', 'REB', 0.6, 0.05), ('ast', 'AST', 0.4, 0.05), ('fg3m', '3PM', 0.3, 0.05),
  ('pra', 'PRA', 1.9, 0.05), ('pr', 'P+R', 1.7, 0.05), ('pa', 'P+A', 1.6, 0.05), ('ra', 'R+A', 0.8, 0.05)
) as t(market, stat, proj_edge_min, prob_edge_min);

-- ---------------------------------------------------------------- building block 1: projection x line pairs
-- purpose 'current': the latest live projection per player-game x each key's line now (the closing snapshot once
-- it exists). purpose 'flag': every live morning / pre-tip version (the last of each mode before tip) x each key's
-- line at that version's as-of time.
create view edge_pairs as
with k as (   -- PRIZEPICKS_FAIR_ODDS: the price every PrizePicks pick gets, both sides (PropLine sends +100 placeholders)
  select -119 as prizepicks_fair_odds   -- 5-pick Flex break-even per leg, based on PrizePicks payouts as of Sept 2026.
),
pv as not materialized (   -- inlined per use, so a game_id filter reaches projections and prop_lines
  select p.*,
         row_number() over (partition by p.game_id, p.player_key order by p.asof_utc desc)         as rn_latest,
         row_number() over (partition by p.game_id, p.player_key, p.mode order by p.asof_utc desc) as rn_mode
  from projections p
  where p.run_kind = 'live' and p.asof_utc < p.tip_utc
),
cur as (   -- one pass: each key's latest mapped row now, and the game's last closing snapshot before tip
  select l.*,
         max(case when l.player_key is not null and l.fetched_at <= now() then l.fetched_at end)
           over (partition by l.game_id, l.book, l.market, l.propline_player_id)                 as key_last,
         max(case when l.is_closing and l.fetched_at < e.tip_utc then l.fetched_at end)
           over (partition by l.game_id)                                                         as closing_at
  from prop_lines l left join prop_events e on e.game_id = l.game_id
),
cur_lines as (
  select c.* from cur c
  where c.player_key is not null and c.fetched_at = c.key_last and (c.closing_at is null or c.fetched_at >= c.closing_at)
),
flag_pairs as (
  select v.run_id, l.game_id, l.player_key, l.book, l.market, l.propline_player_id, l.line, l.over_price,   -- l.game_id: the
                                                                         -- window's partition column (game_id filter push-down)
         l.under_price, l.suspended, l.is_closing, l.fetched_at,
         max(l.fetched_at) over (partition by v.run_id, l.game_id, l.book, l.market, l.propline_player_id) as key_last
  from pv v
  join prop_lines l on l.game_id = v.game_id and l.player_key = v.player_key and l.fetched_at <= v.asof_utc
  where v.rn_mode = 1 and v.mode in ('morning', 'pretip')
)
select 'current' as purpose, v.run_id, v.mode, v.asof_utc, v.model_version, v.game_id, v.game_date, v.tip_utc,
       v.team, v.opp, v.is_home, v.player_key, v.player_name, v.p_play, v.confidence, v.injury_status,
       v.proj_pts, v.proj_reb, v.proj_ast, v.proj_fg3m, v.proj_pra, v.proj_pr, v.proj_pa, v.proj_ra,
       l.book, l.market, l.propline_player_id, l.line,
       case when l.book = 'prizepicks' then (select prizepicks_fair_odds from k) else l.over_price end  as over_price,
       case when l.book = 'prizepicks' then (select prizepicks_fair_odds from k) else l.under_price end as under_price,
       l.suspended, l.is_closing,
       l.fetched_at
from pv v join cur_lines l on l.game_id = v.game_id and l.player_key = v.player_key
where v.rn_latest = 1
union all
select 'flag', v.run_id, v.mode, v.asof_utc, v.model_version, v.game_id, v.game_date, v.tip_utc,
       v.team, v.opp, v.is_home, v.player_key, v.player_name, v.p_play, v.confidence, v.injury_status,
       v.proj_pts, v.proj_reb, v.proj_ast, v.proj_fg3m, v.proj_pra, v.proj_pr, v.proj_pa, v.proj_ra,
       f.book, f.market, f.propline_player_id, f.line,
       case when f.book = 'prizepicks' then (select prizepicks_fair_odds from k) else f.over_price end  as over_price,
       case when f.book = 'prizepicks' then (select prizepicks_fair_odds from k) else f.under_price end as under_price,
       f.suspended, f.is_closing,
       f.fetched_at
from flag_pairs f join pv v on v.run_id = f.run_id and v.game_id = f.game_id and v.player_key = f.player_key
where f.fetched_at = f.key_last;

-- ---------------------------------------------------------------- building block 2: prices, model, edge
create view edge_calc as
with a as (
  select e.*,
         case when e.over_price is null then null when e.over_price < 0 then -e.over_price / (100.0 - e.over_price)
              else 100.0 / (e.over_price + 100.0) end                                    as imp_over,
         case when e.under_price is null then null when e.under_price < 0 then -e.under_price / (100.0 - e.under_price)
              else 100.0 / (e.under_price + 100.0) end                                   as imp_under,
         case when e.over_price is null then null when e.over_price < 0 then 1 + 100.0 / (-e.over_price)
              else 1 + e.over_price / 100.0 end                                          as dec_over,
         case when e.under_price is null then null when e.under_price < 0 then 1 + 100.0 / (-e.under_price)
              else 1 + e.under_price / 100.0 end                                         as dec_under,
         case e.market when 'pts' then e.proj_pts when 'reb' then e.proj_reb when 'ast' then e.proj_ast
                       when 'fg3m' then e.proj_fg3m when 'pra' then e.proj_pra when 'pr' then e.proj_pr
                       when 'pa' then e.proj_pa when 'ra' then e.proj_ra end              as projection,
         case e.market when 'pts' then 2 when 'reb' then 3 when 'ast' then 4 when 'fg3m' then 5 when 'pra' then 9
                       when 'pr' then 10 when 'pa' then 11 when 'ra' then 12 end          as si,
         cast(floor(e.line) as int) + 1                                                   as k_over,
         (e.line = floor(e.line))                                                         as is_int
  from edge_pairs e
),
b as (   -- survival P(X >= k) from the projection version's distribution (sql/008), when it exists
  select a.*, a.imp_over / (a.imp_over + a.imp_under) as nv_over, a.imp_under / (a.imp_over + a.imp_under) as nv_under,
         d.run_id is not null as has_dist,
         case when d.run_id is null then null
              when a.k_over < d.sf_lo[a.si] then 1.0 when a.k_over >= d.sf_lo[a.si] + d.sf_n[a.si] then 0.0
              else d.sf[d.sf_off[a.si] + a.k_over - d.sf_lo[a.si] + 1] / 10000.0 end    as s_over,
         case when d.run_id is null then null
              when a.k_over - 1 < d.sf_lo[a.si] then 1.0 when a.k_over - 1 >= d.sf_lo[a.si] + d.sf_n[a.si] then 0.0
              else d.sf[d.sf_off[a.si] + a.k_over - 1 - d.sf_lo[a.si] + 1] / 10000.0 end as s_line
  from a
  left join projection_dists d on d.run_id = a.run_id and d.game_id = a.game_id and d.player_key = a.player_key
),
c0 as (
  select b.*, t.stat, t.proj_edge_min, t.prob_edge_min,
         b.s_over                                                                        as p_over_raw,
         case when b.is_int then b.s_line - b.s_over else 0.0 end                         as p_push,
         1.0 - b.s_line + case when b.is_int then 0.0 else b.s_line - b.s_over end        as p_under_raw,
         b.projection - b.line                                                           as proj_minus_line
  from b join v_edge_thresholds t on t.market = b.market
),
c as (   -- M8 go-live (2026-11-07, reports/m8_golive_2026.md): the simulation alone is overconfident against the market
         -- (64% claimed -> 56% hit), so P(over) / P(under) = MODEL_W x simulation + (1 - MODEL_W) x this offer's no-vig
         -- probability (PrizePicks: 50/50, its -119/-119 has no vig to remove), push mass kept from the simulation.
         -- MODEL_W = 0.4 fitted on 10/25-10/31 by Brier, tested 11/1-11/6: better calibrated than the market alone.
         -- No market price (one side missing): raw simulation, and the edge stays a projection edge as before.
  select c0.*,
         case when c0.p_over_raw is null or c0.nv_over is null then c0.p_over_raw
              else 0.4 * c0.p_over_raw + 0.6 * c0.nv_over * (1.0 - c0.p_push) end         as p_over_v1,
         case when c0.p_under_raw is null or c0.nv_under is null then c0.p_under_raw
              else 0.4 * c0.p_under_raw + 0.6 * c0.nv_under * (1.0 - c0.p_push) end       as p_under_v1
  from c0
),
d as (
  select c.*,
         case when c.p_over_v1 is not null and c.nv_over is not null then 'probability' else 'projection' end as edge_type_v1,
         c.p_over_v1 - case when c.book = 'prizepicks' then c.imp_over else c.nv_over end    as edge_over,    -- PrizePicks:
         c.p_under_v1 - case when c.book = 'prizepicks' then c.imp_under else c.nv_under end as edge_under   -- vs break-even
  from c
),
e as (
  select d.*,
         case when d.edge_type_v1 = 'probability' then case when d.edge_over >= d.edge_under then 'over' else 'under' end
              when d.proj_minus_line > 0 then 'over' when d.proj_minus_line < 0 then 'under' end    as model_side_v1,
         case when d.edge_type_v1 = 'probability' then greatest(d.edge_over, d.edge_under) end       as prob_edge_v1
  from d
),
f as (
  select e.*,
         -- From the Monte Carlo switch (2026-11-08) only probability edges count (user 2026-11-12: the projection-gap
         -- fallback, player without a distribution or a one-sided price, went 9 picks / -5.5u in its first days):
         -- no edge_ratio -> never flagged, never on the board. Earlier dates keep their projection edges (history).
         case when e.edge_type_v1 = 'probability' then e.prob_edge_v1 / e.prob_edge_min
              when e.game_date < date '2026-11-08' then abs(e.proj_minus_line) / e.proj_edge_min end  as edge_ratio_v1,
         row_number() over (partition by e.purpose, e.run_id, e.game_id, e.book, e.market, e.propline_player_id
                            order by abs(coalesce(e.imp_over / (e.imp_over + e.imp_under), 0.5) - 0.5), e.line) as rn_main
  from e
),
-- ---- edge rule v2 (sql/042 for the parameters and the formula; research reports/model_fix_2026_11.md)
g as (   -- main line per book only; sc = simulated P(over | no push) at this line
  select f.*, r.c_fit, r.edge_shrink, r.edge_ev_min, r.best_shrink, r.best_ev_min, r.live_from,
         coalesce(z.center, 0.0)                                                                   as v2_center,
         case when f.p_over_raw is null or f.p_push is null or f.p_push >= 1 then null
              else least(greatest(f.p_over_raw / (1.0 - f.p_push), 0.02), 0.98) end                as v2_sc
  from f
  left join edge_rule_config r on r.id = 1
  left join edge_rule_centers z on z.market = f.market
  where f.rn_main = 1
),
h as (   -- market consensus per prop, as an offset from the simulation: mean (no-vig over - sc) over sportsbooks
         -- (not Fliff: added 2026-11-24 as a shown offer only, never in the consensus or flagged, sql/059)
  select g.*,
         avg(case when g.book not in ('prizepicks', 'underdog', 'fliff') and not g.suspended and g.nv_over is not null
                       and g.v2_sc is not null then g.nv_over - g.v2_sc end)
           over (partition by g.purpose, g.run_id, g.game_id, g.player_key, g.market)               as v2_adj
  from g
),
i as (
  select h.*,
         case when h.v2_adj is null or h.v2_sc is null or h.c_fit is null then null
              else least(greatest(h.v2_sc + h.v2_adj, 0.02), 0.98) end                             as v2_fair
  from h
),
j as (
  select i.*,
         case when i.v2_fair is not null then ln(i.v2_fair / (1 - i.v2_fair)) end                  as v2_lf,
         case when i.v2_fair is not null
              then ln(i.v2_sc / (1 - i.v2_sc)) - ln(i.v2_fair / (1 - i.v2_fair)) - i.v2_center end  as v2_dc
  from i
),
k2 as (
  select j.*,
         case when j.v2_lf is not null then 1.0 / (1.0 + exp(-(j.v2_lf + j.c_fit * j.edge_shrink * j.v2_dc))) end as v2_pe,
         case when j.v2_lf is not null then 1.0 / (1.0 + exp(-(j.v2_lf + j.c_fit * j.best_shrink * j.v2_dc))) end as v2_pb
  from j
),
l2 as (   -- EV per unit at this offer's own price (push returns the stake)
  select k2.*,
         (1 - k2.p_push) * (k2.v2_pe * k2.dec_over - 1)                                            as v2_evo,
         (1 - k2.p_push) * ((1 - k2.v2_pe) * k2.dec_under - 1)                                     as v2_evu,
         (1 - k2.p_push) * (k2.v2_pb * k2.dec_over - 1)                                            as v2_evo_best,
         (1 - k2.p_push) * ((1 - k2.v2_pb) * k2.dec_under - 1)                                     as v2_evu_best,
         coalesce(k2.v2_pe is not null and k2.dec_over is not null and k2.dec_under is not null
                  and k2.book not in ('pinnacle', 'fliff') and not k2.suspended, false)           as v2_elig
  from k2
),
m2 as (
  select l2.*,
         case when l2.v2_evo >= l2.v2_evu then 'over' else 'under' end                             as v2_side,
         greatest(l2.v2_evo, l2.v2_evu)                                                            as v2_ev,
         case when l2.v2_evo_best >= l2.v2_evu_best then 'over' else 'under' end                   as v2_side_best,
         greatest(l2.v2_evo_best, l2.v2_evu_best)                                                  as v2_ev_best
  from l2
),
n2 as (   -- each prop's best EV (eligible offers), then the player's top prop per game (1 bet per player-game)
  select m2.*,
         max(case when m2.v2_elig then m2.v2_ev end)
           over (partition by m2.purpose, m2.run_id, m2.game_id, m2.player_key, m2.market)          as v2_prop_ev,
         max(case when m2.v2_elig then m2.v2_ev_best end)
           over (partition by m2.purpose, m2.run_id, m2.game_id, m2.player_key, m2.market)          as v2_prop_ev_best
  from m2
),
o2 as (
  select n2.*,
         dense_rank() over (partition by n2.purpose, n2.run_id, n2.game_id, n2.player_key
                            order by n2.v2_prop_ev desc nulls last, n2.market)                     as v2_rank,
         dense_rank() over (partition by n2.purpose, n2.run_id, n2.game_id, n2.player_key
                            order by n2.v2_prop_ev_best desc nulls last, n2.market)                as v2_rank_best
  from n2
),
p2 as (
  select o2.*,
         coalesce(o2.v2_elig and o2.v2_ev >= o2.edge_ev_min and o2.v2_rank = 1, false)              as v2_flag,
         coalesce(o2.v2_elig and o2.v2_ev_best >= o2.best_ev_min and o2.v2_rank_best = 1, false)    as v2_flag_best,
         coalesce(o2.live_from is not null and o2.game_date >= o2.live_from, false)                 as v2_live
  from o2
),
q as (   -- the rule in force: v2 from live_from (a best play the edge tier missed keeps its best-tier side / EV)
  select p2.*,
         case when not p2.v2_live then 'v1' else 'v2' end                                          as edge_rule,
         case when not p2.v2_live then p2.p_over_v1 when p2.v2_pe is null then p2.p_over_raw
              else p2.v2_pe * (1 - p2.p_push) end                                                  as p_over,
         case when not p2.v2_live then p2.p_under_v1 when p2.v2_pe is null then p2.p_under_raw
              else (1 - p2.v2_pe) * (1 - p2.p_push) end                                            as p_under,
         case when not p2.v2_live then p2.edge_type_v1 when p2.v2_pe is null then 'projection'
              else 'probability' end                                                               as edge_type,
         case when not p2.v2_live then p2.model_side_v1 when p2.v2_pe is null then null
              when p2.v2_flag_best and not p2.v2_flag then p2.v2_side_best else p2.v2_side end      as model_side,
         case when not p2.v2_live then null when p2.v2_flag_best and not p2.v2_flag then p2.v2_ev_best
              else p2.v2_ev end                                                                    as ev,
         p2.v2_live and p2.v2_flag_best                                                            as best_play
  from p2
),
r as (
  select q.*,
         case when q.edge_rule = 'v1' then q.prob_edge_v1 when q.model_side = 'over'
              then q.p_over - case when q.book = 'prizepicks' then q.imp_over else q.nv_over * (1 - q.p_push) end
              when q.model_side = 'under'
              then q.p_under - case when q.book = 'prizepicks' then q.imp_under else q.nv_under * (1 - q.p_push) end
              end                                                                                  as prob_edge,
         case when q.edge_rule = 'v1' then q.edge_ratio_v1 when q.ev is not null then q.ev / q.edge_ev_min end as edge_ratio,
         case q.model_side when 'over' then q.over_price when 'under' then q.under_price end         as side_price,
         case q.model_side when 'over' then q.dec_over when 'under' then q.dec_under end             as side_decimal,
         case q.model_side when 'over' then q.nv_over when 'under' then q.nv_under end               as side_no_vig,
         case q.model_side when 'over' then q.p_over when 'under' then q.p_under end                 as side_model_p
  from q
)
select r.*,
       case when r.edge_rule = 'v1' then r.model_side is not null and not r.suspended and coalesce(r.edge_ratio >= 1, false)
            else r.model_side is not null and not r.suspended and (r.v2_flag or r.v2_flag_best) end as flagged,
       case when r.edge_ratio is null or r.edge_ratio < 1 then null when r.edge_ratio < 1.5 then '1-1.5x'
            when r.edge_ratio < 2 then '1.5-2x' when r.edge_ratio < 3 then '2-3x' else '3x+' end   as edge_bucket
from r;

-- ---------------------------------------------------------------- 1. v_edges: today's live board
create view edges_live as
with t as (
  select c.*,
         first_value(c.line) over w_over        as best_over_line,
         first_value(c.over_price) over w_over  as best_over_price,
         first_value(c.book) over w_over        as best_over_book,
         first_value(c.line) over w_under       as best_under_line,
         first_value(c.under_price) over w_under as best_under_price,
         first_value(c.book) over w_under       as best_under_book
  from edge_calc c
  where c.purpose = 'current' and c.game_date = cast(now() at time zone 'America/New_York' as date)
  window w_over as (partition by c.game_id, c.player_key, c.market
                    order by c.suspended, c.line asc, c.dec_over desc nulls last, c.book),
         w_under as (partition by c.game_id, c.player_key, c.market
                     order by c.suspended, c.line desc, c.dec_under desc nulls last, c.book)
)
select
  t.game_date,
  t.game_id,
  t.tip_utc,
  case when t.is_home then t.opp || ' @ ' || t.team else t.team || ' @ ' || t.opp end as matchup,
  t.team,
  t.opp                                                        as opponent,
  t.player_key,
  t.player_name,
  t.market,
  t.stat,
  t.book,
  t.line,
  t.over_price,
  t.under_price,
  t.suspended,
  t.fetched_at                                                 as line_fetched_at,
  t.is_closing                                                 as line_is_closing,
  round(t.nv_over::numeric, 3)                                 as no_vig_over,
  round(t.nv_under::numeric, 3)                                as no_vig_under,
  round(t.projection::numeric, 2)                              as projection,
  round(t.proj_minus_line::numeric, 2)                         as proj_minus_line,
  t.model_side,
  round(t.p_over::numeric, 3)                                  as model_p_over,
  round(t.p_under::numeric, 3)                                 as model_p_under,
  round(t.p_push::numeric, 3)                                  as model_p_push,
  round(t.prob_edge::numeric, 3)                               as prob_edge,
  t.edge_type,
  round(t.edge_ratio::numeric, 2)                              as edge_ratio,
  t.flagged,
  case t.model_side when 'over' then t.best_over_line when 'under' then t.best_under_line end   as best_line,
  case t.model_side when 'over' then t.best_over_price when 'under' then t.best_under_price end as best_price,
  case t.model_side when 'over' then t.best_over_book when 'under' then t.best_under_book end   as best_book,
  t.confidence,
  round(t.p_play::numeric, 3)                                  as p_play,
  t.injury_status,
  case t.mode when 'pretip' then 'pre-tip' else t.mode end     as projection_version,
  t.asof_utc                                                   as projected_at,
  t.model_version,
  t.edge_rule,
  t.best_play,
  round(t.ev::numeric, 3)                                      as rule_ev   -- v2 EV of the side (012 computes its own ev)
from t;
create view v_edges as select * from edges_live;

-- ---------------------------------------------------------------- 2. v_line_movement
create view line_movement_live as
with r as (
  select l.*,
         case when l.over_price is null or l.under_price is null then null else
           (case when l.over_price < 0 then -l.over_price / (100.0 - l.over_price) else 100.0 / (l.over_price + 100.0) end)
           / ((case when l.over_price < 0 then -l.over_price / (100.0 - l.over_price) else 100.0 / (l.over_price + 100.0) end)
              + (case when l.under_price < 0 then -l.under_price / (100.0 - l.under_price) else 100.0 / (l.under_price + 100.0) end))
         end as nv_over
  from prop_lines l
),
m as (   -- the main line of each stored snapshot of a key
  select r.*, row_number() over (partition by r.game_id, r.book, r.market, r.propline_player_id, r.fetched_at
                                 order by abs(coalesce(r.nv_over, 0.5) - 0.5), r.line) as rn
  from r
),
s as (
  select m.*, e.tip_utc, e.game_date,
         lag(m.line) over k        as prev_line,
         lag(m.over_price) over k  as prev_over,
         lag(m.under_price) over k as prev_under
  from m join prop_events e on e.game_id = m.game_id
  where m.rn = 1 and m.fetched_at < e.tip_utc
  window k as (partition by m.game_id, m.book, m.market, m.propline_player_id order by m.fetched_at)
),
x as (   -- one pass (no self-joins): opening row of each key, its latest row, move counts, the game's closing time
  select s.*,
         row_number() over k                                                                           as n_first,
         first_value(s.line) over z        as z_line,
         first_value(s.over_price) over z  as z_over,
         first_value(s.under_price) over z as z_under,
         first_value(s.nv_over) over z     as z_nv_over,
         first_value(s.fetched_at) over z  as z_at,
         first_value(s.suspended) over z   as z_suspended,
         sum(case when s.prev_line is not null and s.line <> s.prev_line then 1 else 0 end) over a     as n_line_moves,
         sum(case when s.prev_line is not null and s.line = s.prev_line
                   and (s.over_price is distinct from s.prev_over or s.under_price is distinct from s.prev_under)
                  then 1 else 0 end) over a                                                            as n_price_moves,
         max(case when s.prev_line is not null and s.line <> s.prev_line then s.fetched_at end) over a as last_line_move_at,
         max(case when s.is_closing then s.fetched_at end) over (partition by s.game_id)              as closing_at
  from s
  window k as (partition by s.game_id, s.book, s.market, s.propline_player_id order by s.fetched_at),
         z as (partition by s.game_id, s.book, s.market, s.propline_player_id order by s.fetched_at desc),
         a as (partition by s.game_id, s.book, s.market, s.propline_player_id)
)
select
  o.game_date,
  o.game_id,
  o.tip_utc,
  o.player_key,
  pp.player_name,
  o.market,
  t.stat,
  o.book,
  o.line                                                       as opening_line,
  o.over_price                                                 as opening_over_price,
  o.under_price                                                as opening_under_price,
  round(o.nv_over::numeric, 3)                                 as opening_no_vig_over,
  o.fetched_at                                                 as opened_at,
  o.z_line                                                     as current_line,
  o.z_over                                                     as current_over_price,
  o.z_under                                                    as current_under_price,
  round(o.z_nv_over::numeric, 3)                               as current_no_vig_over,
  o.z_at                                                       as current_at,
  case when o.closing_at is null then 'current'
       when o.z_at = o.closing_at then 'closing' else 'pulled' end as line_status,
  o.z_suspended                                                as suspended_now,
  o.z_line - o.line                                            as line_change,
  o.n_line_moves,
  o.n_price_moves,
  o.last_line_move_at
from x o
join v_edge_thresholds t on t.market = o.market
left join prop_players pp on pp.propline_player_id = o.propline_player_id
where o.n_first = 1;
create view v_line_movement as select * from line_movement_live;

-- ---------------------------------------------------------------- flagged edges (point in time) + closing
create view edge_flags_live as
with cl as (   -- each key's main line in the game's last closing snapshot before tip
  select c.*, row_number() over (partition by c.game_id, c.book, c.market, c.propline_player_id
                                 order by abs(coalesce(c.imp_o / (c.imp_o + c.imp_u), 0.5) - 0.5), c.line) as rn
  from (
    select l.*,
           case when l.over_price is null then null when l.over_price < 0 then -l.over_price / (100.0 - l.over_price)
                else 100.0 / (l.over_price + 100.0) end as imp_o,
           case when l.under_price is null then null when l.under_price < 0 then -l.under_price / (100.0 - l.under_price)
                else 100.0 / (l.under_price + 100.0) end as imp_u
    from prop_closing_lines l
  ) c
)
select
  f.game_date,
  f.game_id,
  f.tip_utc,
  case when f.is_home then f.opp || ' @ ' || f.team else f.team || ' @ ' || f.opp end as matchup,
  f.player_key,
  f.player_name,
  f.market,
  f.stat,
  f.book,
  case f.mode when 'pretip' then 'pre-tip' else f.mode end    as version,
  f.run_id,
  f.asof_utc                                                  as flagged_at,
  f.fetched_at                                                as line_fetched_at,
  f.edge_type,
  f.model_side,
  f.edge_bucket,
  round(f.edge_ratio::numeric, 2)                             as edge_ratio,
  round(f.prob_edge::numeric, 3)                              as prob_edge,
  round(f.projection::numeric, 2)                             as projection,
  round(f.proj_minus_line::numeric, 2)                        as proj_minus_line,
  round(f.side_model_p::numeric, 3)                           as model_p_side,
  f.line                                                      as flag_line,
  f.side_price                                                as flag_price,
  round(f.side_no_vig::numeric, 3)                            as flag_no_vig,
  round(f.side_decimal::numeric, 3)                           as flag_decimal,
  f.confidence,
  round(f.p_play::numeric, 3)                                 as p_play,
  f.model_version,
  cl.line                                                     as closing_line,
  case f.model_side when 'over' then cl.over_price else cl.under_price end as closing_price,
  case when cl.imp_o is null or cl.imp_u is null then null
       when f.model_side = 'over' then cl.imp_o / (cl.imp_o + cl.imp_u) else cl.imp_u / (cl.imp_o + cl.imp_u) end as closing_no_vig,
  f.edge_rule,
  f.best_play,
  round(f.ev::numeric, 3)                                     as ev
from edge_calc f
left join cl on cl.game_id = f.game_id and cl.book = f.book and cl.market = f.market
            and cl.propline_player_id = f.propline_player_id and cl.rn = 1
where f.purpose = 'flag' and f.flagged;
create view v_edge_flags as select * from edge_flags_live;

-- ---------------------------------------------------------------- 3. v_clv: morning flags vs the close
-- line CLV: points the closing line moved toward the model's side (over: close - flag; under: flag - close).
-- price CLV: closing no-vig P(model side) - flag-time no-vig P(model side) (null without two-sided prices; when
-- the line also moved it compares different lines: read with same_line).
create view v_clv as
select
  game_date, game_id, tip_utc, matchup, player_key, player_name, market, stat, book, flagged_at, line_fetched_at,
  edge_type, model_side, edge_bucket, edge_ratio, prob_edge, projection, confidence, p_play,
  flag_line, flag_price, flag_no_vig, closing_line, closing_price, round(closing_no_vig::numeric, 3) as closing_no_vig,
  closing_line is not null                                                                   as has_closing,
  closing_line = flag_line                                                                   as same_line,
  case when closing_line is null then null when model_side = 'over' then closing_line - flag_line
       else flag_line - closing_line end                                                     as line_clv,
  round((closing_no_vig - flag_no_vig)::numeric, 3)                                          as price_clv,
  case when closing_line is null then 'no closing line'
       when (case when model_side = 'over' then closing_line - flag_line else flag_line - closing_line end) > 0 then 'toward model'
       when (case when model_side = 'over' then closing_line - flag_line else flag_line - closing_line end) < 0 then 'away from model'
       when closing_no_vig - flag_no_vig > 0 then 'toward model'
       when closing_no_vig - flag_no_vig < 0 then 'away from model'
       else 'no move' end                                                                    as clv_direction
from v_edge_flags
where version = 'morning';

-- ---------------------------------------------------------------- 4. v_edge_results + v_edge_summary
-- Every flag (morning and pre-tip versions) graded against the box score of that projection's grade row.
-- result: win / loss / push at the flag-time line; void = he did not play (book rules void the prop); no result
-- = team-game failed the data-quality gate; pending = not graded yet. profit: 1 unit flat at the flag-time price
-- (win = decimal - 1, loss = -1, push / void = 0; PrizePicks at PRIZEPICKS_FAIR_ODDS); null without a price.
create view v_edge_results as
with g as (
  select f.*,
         gr.played, gr.dq_excluded,
         case f.market when 'pts' then gr.act_pts when 'reb' then gr.act_reb when 'ast' then gr.act_ast
                       when 'fg3m' then gr.act_fg3m when 'pra' then gr.act_pra when 'pr' then gr.act_pr
                       when 'pa' then gr.act_pa when 'ra' then gr.act_ra end as actual
  from v_edge_flags f
  left join grades gr on gr.run_id = f.run_id and gr.game_id = f.game_id and gr.player_key = f.player_key
),
r as (
  select g.*,
         case when g.played is null then 'pending' when not g.played then 'void' when g.dq_excluded then 'no result'
              when g.actual = g.flag_line then 'push'
              when (g.model_side = 'over' and g.actual > g.flag_line) or (g.model_side = 'under' and g.actual < g.flag_line) then 'win'
              else 'loss' end as result
  from g
)
select
  game_date, game_id, matchup, player_key, player_name, market, stat, book, version, flagged_at, edge_type, model_side,
  edge_bucket, edge_ratio, prob_edge, projection, confidence, p_play, flag_line, flag_price, closing_line, actual, result,
  case when flag_decimal is null or result in ('pending', 'no result') then null
       when result = 'win' then round((flag_decimal - 1)::numeric, 3) when result = 'loss' then -1.0 else 0.0 end as profit,
  case when closing_line is null then null when model_side = 'over' then closing_line - flag_line
       else flag_line - closing_line end                                                     as line_clv,
  round((closing_no_vig - flag_no_vig)::numeric, 3)                                          as price_clv,
  edge_rule, best_play, ev
from r;

-- Summary over graded flags (win / loss / push), one row per (dimension, level): all, edge bucket, market, book,
-- confidence, version, edge type. hit_rate = wins / (wins + losses); roi = profit / priced bets (flat 1 unit).
create view edge_summary_live as
with x as (
  select * from v_edge_results where result in ('win', 'loss', 'push')
),
s as (
  select
    case when grouping(edge_bucket) = 0 then 'edge_bucket' when grouping(market) = 0 then 'market'
         when grouping(book) = 0 then 'book' when grouping(confidence) = 0 then 'confidence'
         when grouping(version) = 0 then 'version' when grouping(edge_type) = 0 then 'edge_type' else 'all' end as dimension,
    coalesce(edge_bucket, market, book, confidence, version, edge_type, 'all')                          as level,
    count(*)                                                                                             as n,
    sum(case when result = 'win' then 1 else 0 end)                                                      as wins,
    sum(case when result = 'loss' then 1 else 0 end)                                                     as losses,
    sum(case when result = 'push' then 1 else 0 end)                                                     as pushes,
    count(profit)                                                                                        as n_priced,
    sum(profit)                                                                                          as profit,
    avg(line_clv)                                                                                        as avg_line_clv,
    avg(price_clv)                                                                                       as avg_price_clv,
    min(game_date)                                                                                       as first_date,
    max(game_date)                                                                                       as last_date
  from x
  group by grouping sets ((), (edge_bucket), (market), (book), (confidence), (version), (edge_type))
)
select dimension, level, n, wins, losses, pushes,
       round((wins * 1.0 / nullif(wins + losses, 0))::numeric, 3) as hit_rate,
       n_priced,
       round(profit::numeric, 2)                                  as profit,
       round((profit / nullif(n_priced, 0))::numeric, 3)          as roi,
       round(avg_line_clv::numeric, 2)                            as avg_line_clv,
       round(avg_price_clv::numeric, 3)                           as avg_price_clv,
       first_date, last_date
from s;
create view v_edge_summary as select * from edge_summary_live;

-- ---------------------------------------------------------------- grants: SELECT on the new v_* views only
revoke all on edge_pairs, edge_calc, edges_live, line_movement_live, edge_flags_live, edge_summary_live from anon, authenticated;
grant select on v_edges, v_line_movement, v_edge_flags, v_clv, v_edge_results, v_edge_summary, v_edge_thresholds to anon;
