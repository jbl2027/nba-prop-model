-- Public pages: what signed-out visitors may read (the landing-page results box, Edge Results and CLV).
-- Run in the Supabase SQL editor after 015, and again after re-running 007, 013 or 015 (they drop these views) or
-- the frontend's supabase/auth-setup.sql. Re-runnable.
--
-- v_public_edge_results  v_edge_results_props without 'pending' rows: graded picks only. A pick appears after its
--                        game is graded (overnight run), so today's picks are never visible signed out.
-- v_public_summary       one row per period for the landing page: 'last_night' (the latest graded date),
--                        'last_7_days' (the 7 dates ending there) and 'season' (since Aug 1 of the season).
--                        2026-27: every period starts no earlier than 2026-11-08, the first Monte Carlo (M8) slate
--                        (user 2026-11-11: the old projection-only model, +2.6% ROI on 5,942 props, is no longer counted).
--                        Picks = once per prop (scope 'best', is_final), as on Edge Results. hit_rate excludes pushes;
--                        units = flat 1-unit profit; roi = units / priced picks. clv_beat = props whose line or price
--                        moved toward the model by close / props with a closing line (v_clv_daily, as on the CLV page).
--                        Every period is shown whatever its sign. Materialized (a full season takes seconds, too slow
--                        per landing-page visit), refreshed every 30 min by pg_cron job 'nbaprops-public-summary'.
drop materialized view if exists v_public_summary;
drop view if exists v_public_edge_results;

create view v_public_edge_results as
select * from v_edge_results_props where result <> 'pending';

create materialized view v_public_summary as
with e as (
  select game_date, result, profit from v_edge_results_props
  where scope = 'best' and is_final and result in ('win', 'loss', 'push')
    and (edge_rule = 'v1' or best_play)   -- v2 dates: the record counts best plays only (sql/042)
),
d as (
  select max(game_date) as last_date,
         case when max(game_date) >= date '2026-11-08' then date '2026-11-08' end as model_start   -- Monte Carlo (M8) live
  from e
),
cfg as (select live_from, public_from from edge_rule_config where id = 1),   -- sql/042 / 043
p as (
  select 'last_night' as period, 1 as sort, last_date as from_date, last_date as to_date from d
  union all
  select 'last_7_days', 2, greatest(last_date - 6, coalesce(model_start, last_date - 6)), last_date from d
  union all
  select 'season', 3, greatest(make_date(cast(extract(year from last_date) as int) - case when extract(month from last_date) < 8
                                then 1 else 0 end, 8, 1), coalesce(model_start, date '1900-01-01')), last_date from d
  union all   -- edge rule v2: backtest (live_from .. public_from - 1, never posted at the time) and live (public_from on)
  select 'model_backtest', 4, cfg.live_from, cfg.public_from - 1 from cfg
  where cfg.live_from is not null and cfg.public_from is not null and cfg.public_from > cfg.live_from
  union all
  select 'model_live', 5, cfg.public_from, greatest(d.last_date, cfg.public_from) from d, cfg where cfg.public_from is not null
),
r as (
  select p.period,
         count(e.result) filter (where e.result = 'win')  as wins,
         count(e.result) filter (where e.result = 'loss') as losses,
         count(e.result) filter (where e.result = 'push') as pushes,
         count(e.profit)                                  as priced,
         sum(e.profit)                                    as units
  from p left join e on e.game_date between p.from_date and p.to_date
  group by p.period
),
k as (   -- the same props and rule as Edge Results' "Beat the close" (2026-11-18: the two pages must agree)
  select game_date, line_clv, price_clv from v_edge_results_props
  where scope = 'best' and is_final and line_clv is not null and (edge_rule = 'v1' or best_play)
),
c as (
  select p.period,
         count(k.line_clv) filter (where k.line_clv > 0 or (k.line_clv = 0 and coalesce(k.price_clv, 0) > 0)) as clv_toward,
         count(k.line_clv)                                                                                as clv_props
  from p left join k on k.game_date between p.from_date and p.to_date
  group by p.period
)
select p.period, p.sort, p.from_date, p.to_date,
       (select min(game_date) from e where game_date between p.from_date and p.to_date) as first_graded_date,
       r.wins + r.losses + r.pushes                                       as picks,
       r.wins, r.losses, r.pushes,
       round(r.wins * 1.0 / nullif(r.wins + r.losses, 0), 4)               as hit_rate,
       round(coalesce(r.units, 0), 2)                                      as units,
       round(r.units / nullif(r.priced, 0), 4)                             as roi,
       c.clv_props,
       round(c.clv_toward * 1.0 / nullif(c.clv_props, 0), 4)               as clv_beat
from p join r on r.period = p.period join c on c.period = p.period;
create unique index v_public_summary_period on v_public_summary (period);   -- lets the refresh run concurrently

select cron.schedule('nbaprops-public-summary', '*/30 * * * *', 'refresh materialized view concurrently v_public_summary');

-- Signed-out (anon) access: only the public pages. Everything else the dashboard reads is signed-in only.
revoke select on v_projections_latest, v_projection_versions, v_results, v_daily_accuracy, v_games, v_pipeline_health,
  v_edges, v_line_movement, v_edge_flags, v_clv, v_edge_results, v_edge_summary, v_edge_thresholds, prop_edges_grouped,
  v_clv_offers, v_clv_props, v_edge_results_props from anon;
revoke all on v_public_edge_results, v_public_summary from anon, authenticated;
grant select on v_public_edge_results, v_public_summary, v_clv_daily, v_clv_by_market, v_clv_by_book to anon, authenticated;
-- Signed-in only, not covered by auth-setup.sql (Today's player search and the player profile read it; sql/020).
grant select on v_projections_latest to authenticated;
