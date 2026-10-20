-- Milestone 8 distribution storage (phase2). Run once in the Supabase SQL editor after 001-006 (007 = edge views on
-- main). Idempotent. Written by live slate runs with NBAPROPS_SIM=on (nbaprops/pipeline/sim_live.py) and by the
-- nightly monitor (NBAPROPS_MONITOR=on, nbaprops/monitor.py). No anon grants: the dashboard (Milestone 10) decides
-- what to expose; these views run as owner like sql/003.
--
-- Stat order in every array (1-based in SQL): 1 min, 2 pts, 3 reb, 4 ast, 5 fg3m, 6 stl, 7 blk, 8 tov, 9 pra,
-- 10 pr, 11 pa, 12 ra. Distributions are conditional on playing (P(play) is on the projections row).

-- ---------------------------------------------------------------- one row per projection version x player-game
create table if not exists projection_dists (
  run_id      text not null,                 -- = projections.run_id (champion rows only; shadow rows have none)
  game_id     text not null,
  player_key  text not null,
  q           smallint[] not null,           -- 12 stats x (p10, p25, p50, p75, p90): q[(s-1)*5 + j], integer values
  mean_x10    smallint[] not null,           -- 12 means x 10
  sf_lo       smallint[] not null,           -- 12: first k of the stored survival window
  sf_n        smallint[] not null,           -- 12: window lengths
  sf_off      smallint[] not null,           -- 12: 0-based offsets into sf
  sf          smallint[] not null,           -- concatenated windows: P(X >= k) x 10000 for k = lo .. lo + n - 1;
                                             -- k < lo -> 1, k >= lo + n -> 0 (window = where 0.001 < P < 0.999)
  m6_x10      smallint[],                    -- raw Milestone 6 minutes q10, q50, q90 x 10 (conformal input)
  recal       text not null,                 -- calibration in force: backtest-<date> | live-<date> (sim_recal)
  primary key (run_id, game_id, player_key)
);
alter table projection_dists enable row level security;

-- ---------------------------------------------------------------- live recalibration windows (nightly)
create table if not exists sim_recal (
  asof_date    date primary key,             -- applies to slates after this date
  payload      jsonb not null,               -- {c_lo, c_hi, knots, maps: {stat: R(p) at knots}, window: {...}}
  computed_utc timestamptz not null
);
alter table sim_recal enable row level security;

-- ---------------------------------------------------------------- graded distributions (nightly)
-- Latest version per (player-game, mode) of live champion rows, players who played (min >= 1, no DQ flag).
create table if not exists dist_grades (
  run_id      text not null,
  game_id     text not null,
  player_key  text not null,
  game_date   date not null,
  mode        text not null,                 -- morning | pretip
  model_version text not null,
  pit         smallint[] not null,           -- 12 randomized PITs x 10000, recalibrated distribution (as served)
  pit_raw     smallint[] not null,           -- 12 PITs before recalibration (inverse map; feeds the next window)
  crps_x100   int[] not null,                -- 12 CRPS x 100 (integer-grid estimator)
  graded_utc  timestamptz not null,
  primary key (run_id, game_id, player_key)
);
create index if not exists dist_grades_date on dist_grades (game_date);
alter table dist_grades enable row level security;

-- ---------------------------------------------------------------- views
-- Long form: one row per projection version x player-game x stat.
create or replace view v_projection_dists as
select d.run_id, d.game_id, d.player_key, p.mode, p.asof_utc, p.game_date, p.model_version, p.p_play, s.stat,
       d.q[(s.i - 1) * 5 + 1] as p10, d.q[(s.i - 1) * 5 + 2] as p25, d.q[(s.i - 1) * 5 + 3] as p50,
       d.q[(s.i - 1) * 5 + 4] as p75, d.q[(s.i - 1) * 5 + 5] as p90, d.mean_x10[s.i] / 10.0 as mean, d.recal
from projection_dists d
join projections p on p.run_id = d.run_id and p.game_id = d.game_id and p.player_key = d.player_key
cross join (select * from (values (1, 'min'), (2, 'pts'), (3, 'reb'), (4, 'ast'), (5, 'fg3m'), (6, 'stl'), (7, 'blk'),
                                  (8, 'tov'), (9, 'pra'), (10, 'pr'), (11, 'pa'), (12, 'ra')) v(i, stat)) s
where p.run_kind = 'live';

-- P(over) / P(under) / P(push) for every collected prop line (sql/004 prop_lines; main lines only), from the
-- projection version in force when the line was fetched (latest live run with as-of <= fetched_at; lines fetched
-- before the day's first run use that first run). Over = X > line, push = X = line (integer lines only).
create or replace view v_prop_probs as
with l as (
  select pl.game_id, pl.book, pl.market, pl.player_key, pl.line, pl.over_price, pl.under_price, pl.suspended,
         pl.is_closing, pl.fetched_at,
         case pl.market when 'pts' then 2 when 'reb' then 3 when 'ast' then 4 when 'fg3m' then 5 when 'pra' then 9
                        when 'pr' then 10 when 'pa' then 11 when 'ra' then 12 end as si
  from prop_lines pl
  where pl.player_key is not null
), d as (
  select x.run_id, x.game_id, x.player_key, x.sf_lo, x.sf_n, x.sf_off, x.sf, p.mode, p.asof_utc, p.p_play,
         p.model_version
  from projection_dists x
  join projections p on p.run_id = x.run_id and p.game_id = x.game_id and p.player_key = x.player_key
  where p.run_kind = 'live'
), m as (
  select l.*, v.run_id, v.mode, v.asof_utc, v.p_play, v.model_version, v.sf_lo[l.si] as lo, v.sf_n[l.si] as n,
         v.sf_off[l.si] as off, v.sf, cast(floor(l.line) as int) + 1 as k_over, (l.line = floor(l.line)) as is_int
  from l
  join lateral (
    select d.* from d
    where d.game_id = l.game_id and d.player_key = l.player_key
    order by (d.asof_utc <= l.fetched_at) desc,
             case when d.asof_utc <= l.fetched_at then d.asof_utc end desc,
             d.asof_utc asc
    limit 1) v on true
  where l.si is not null
), s as (
  select m.*,
         case when k_over < lo then 1.0 when k_over >= lo + n then 0.0
              else sf[off + k_over - lo + 1] / 10000.0 end as s_over,
         case when k_over - 1 < lo then 1.0 when k_over - 1 >= lo + n then 0.0
              else sf[off + k_over - 1 - lo + 1] / 10000.0 end as s_line
  from m
)
select game_id, book, market, player_key, line, over_price, under_price, suspended, is_closing, fetched_at,
       run_id as dist_run_id, mode as dist_mode, asof_utc as dist_asof_utc, model_version, p_play,
       s_over as p_over,
       case when is_int then s_line - s_over else 0.0 end as p_push,
       1.0 - s_over - case when is_int then s_line - s_over else 0.0 end as p_under
from s;
