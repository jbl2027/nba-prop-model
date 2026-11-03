-- Milestone 10 (minimal): dashboard data layer for the Lovable frontend. Run once in the Supabase SQL
-- editor after 001 and 002. Idempotent (re-running replaces the views and re-applies the grants).
--
-- Security model
--   * The dashboard uses the anon key. anon may SELECT the six v_* views below and nothing else.
--   * Raw tables keep RLS on with no policies, and all anon/authenticated privileges on them are revoked.
--   * The views run with their owner's rights (Postgres default; Supabase's linter calls this a
--     "security definer view"). That is deliberate: it lets anon read the chosen columns without any
--     policy that would open the raw tables. Every view joins or aggregates, so none is updatable, and
--     only SELECT is granted anyway.
--   * Functions (e.g. table_sizes from 001) are not callable by anon/authenticated.
--   * Only live runs are shown (replay/test rows never reach Supabase, and are filtered out regardless).

-- ---------------------------------------------------------------- season-average baseline
-- Written by the overnight job for every player-game it ingests (scripts/daily.py, overnight.season_avg_baseline).
create table if not exists baseline_preds (
  game_id      text not null,
  player_key   text not null,
  method       text not null,                -- season_avg
  game_date    date not null,
  season       text not null,
  source       text not null,                -- this_season | last_season (before his first game of a season)
  n_games      int not null,                 -- games averaged
  b_min real, b_pts real, b_reb real, b_ast real, b_fg3m real, b_stl real, b_blk real, b_tov real,
  b_pra real, b_pr real, b_pa real, b_ra real,
  computed_utc timestamptz not null,
  primary key (game_id, player_key, method)
);
create index if not exists baseline_preds_date on baseline_preds (game_date);
alter table baseline_preds enable row level security;

-- ---------------------------------------------------------------- lock down raw objects
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke execute on all functions in schema public from public, anon, authenticated;
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke all on sequences from anon, authenticated;
alter default privileges in schema public revoke execute on functions from public, anon, authenticated;

-- ---------------------------------------------------------------- views
drop view if exists v_daily_accuracy;
drop view if exists v_results;
drop view if exists v_projections_latest;
drop view if exists v_projection_versions;
drop view if exists v_games;
drop view if exists v_pipeline_health;

-- Every live projection version (early, morning, pre-tip) per player-game.
create view v_projection_versions as
select
  p.game_date,
  p.game_id,
  case when p.is_home then p.opp || ' @ ' || p.team else p.team || ' @ ' || p.opp end as matchup,
  p.team,
  p.opp                                                   as opponent,
  case when p.is_home then 'home' else 'away' end         as home_away,
  p.tip_utc,
  p.player_key,
  p.player_name,
  coalesce(pl.position, eb.position, p.pos_group)         as position,
  p.injury_status,
  round(p.p_play::numeric, 3)                             as p_play,
  p.confidence,
  round((p.p_play * p.proj_min)::numeric, 1)              as exp_min,
  round(p.proj_min::numeric, 1)  as min,
  round(p.proj_pts::numeric, 1)  as pts,
  round(p.proj_reb::numeric, 1)  as reb,
  round(p.proj_ast::numeric, 1)  as ast,
  round(p.proj_fg3m::numeric, 2) as fg3m,
  round(p.proj_stl::numeric, 2)  as stl,
  round(p.proj_blk::numeric, 2)  as blk,
  round(p.proj_tov::numeric, 2)  as tov,
  round(p.proj_pra::numeric, 1)  as pra,
  round(p.proj_pr::numeric, 1)   as pr,
  round(p.proj_pa::numeric, 1)   as pa,
  round(p.proj_ra::numeric, 1)   as ra,
  case p.mode when 'pretip' then 'pre-tip' else p.mode end as version,
  p.asof_utc                                              as created_at,
  p.model_version,
  -- game_date in the partition (one date per game, same result): a game_date filter then reads only that date
  row_number() over (partition by p.game_date, p.game_id, p.player_key order by p.asof_utc desc) = 1 as is_latest
from projections p
left join players pl on pl.nba_player_id::text = p.player_key
left join espn_bios eb on eb.espn_player_id = p.espn_player_id
where p.run_kind = 'live';

-- Latest version per player-game (what the dashboard shows by default).
create view v_projections_latest as
select * from v_projection_versions where is_latest;

-- Graded player-games: the last version made before tip vs the actual box score.
create view v_results as
with last_pre as (
  select distinct on (p.game_id, p.player_key) p.*
  from projections p
  where p.run_kind = 'live' and p.asof_utc < p.tip_utc
  order by p.game_id, p.player_key, p.asof_utc desc
)
select
  lp.game_date,
  lp.game_id,
  case when lp.is_home then lp.opp || ' @ ' || lp.team else lp.team || ' @ ' || lp.opp end as matchup,
  lp.team,
  lp.opp                                                   as opponent,
  case when lp.is_home then 'home' else 'away' end         as home_away,
  lp.player_key,
  lp.player_name,
  case lp.mode when 'pretip' then 'pre-tip' else lp.mode end as version,
  lp.asof_utc                                              as projected_at,
  round(lp.p_play::numeric, 3)                             as p_play,
  lp.confidence,
  g.played,
  g.dq_excluded,
  g.played and not g.dq_excluded                           as graded,
  round(lp.proj_min::numeric, 2) as proj_min,  g.act_min,  round(g.err_min::numeric, 2)  as err_min,
  round(lp.proj_pts::numeric, 2) as proj_pts,  g.act_pts,  round(g.err_pts::numeric, 2)  as err_pts,
  round(lp.proj_reb::numeric, 2) as proj_reb,  g.act_reb,  round(g.err_reb::numeric, 2)  as err_reb,
  round(lp.proj_ast::numeric, 2) as proj_ast,  g.act_ast,  round(g.err_ast::numeric, 2)  as err_ast,
  round(lp.proj_fg3m::numeric, 2) as proj_fg3m, g.act_fg3m, round(g.err_fg3m::numeric, 2) as err_fg3m,
  round(lp.proj_stl::numeric, 2) as proj_stl,  g.act_stl,  round(g.err_stl::numeric, 2)  as err_stl,
  round(lp.proj_blk::numeric, 2) as proj_blk,  g.act_blk,  round(g.err_blk::numeric, 2)  as err_blk,
  round(lp.proj_tov::numeric, 2) as proj_tov,  g.act_tov,  round(g.err_tov::numeric, 2)  as err_tov,
  round(lp.proj_pra::numeric, 2) as proj_pra,  g.act_pra,  round(g.err_pra::numeric, 2)  as err_pra,
  round(lp.proj_pr::numeric, 2)  as proj_pr,   g.act_pr,   round(g.err_pr::numeric, 2)   as err_pr,
  round(lp.proj_pa::numeric, 2)  as proj_pa,   g.act_pa,   round(g.err_pa::numeric, 2)   as err_pa,
  round(lp.proj_ra::numeric, 2)  as proj_ra,   g.act_ra,   round(g.err_ra::numeric, 2)   as err_ra
from last_pre lp
join grades g on g.run_id = lp.run_id and g.game_id = lp.game_id and g.player_key = lp.player_key;

-- Per date and stat: model MAE vs the season-average baseline on the same player-games, + rolling 7 days.
create view v_daily_accuracy as
with r as (
  select v.game_date, s.stat, s.err, s.act, s.base
  from v_results v
  left join baseline_preds b on b.game_id = v.game_id and b.player_key = v.player_key and b.method = 'season_avg'
  cross join lateral (values
    ('MIN', v.err_min, v.act_min, b.b_min), ('PTS', v.err_pts, v.act_pts, b.b_pts),
    ('REB', v.err_reb, v.act_reb, b.b_reb), ('AST', v.err_ast, v.act_ast, b.b_ast),
    ('3PM', v.err_fg3m, v.act_fg3m, b.b_fg3m), ('STL', v.err_stl, v.act_stl, b.b_stl),
    ('BLK', v.err_blk, v.act_blk, b.b_blk), ('TOV', v.err_tov, v.act_tov, b.b_tov),
    ('PRA', v.err_pra, v.act_pra, b.b_pra), ('P+R', v.err_pr, v.act_pr, b.b_pr),
    ('P+A', v.err_pa, v.act_pa, b.b_pa), ('R+A', v.err_ra, v.act_ra, b.b_ra)
  ) as s(stat, err, act, base)
  where v.graded
),
d as (
  select game_date, stat,
         count(*)                                              as n_graded,
         sum(abs(err))                                         as model_abs_all,
         count(base)                                           as n_compared,
         sum(abs(err)) filter (where base is not null)         as model_abs_cmp,
         sum(abs(base - act)) filter (where base is not null)  as base_abs_cmp
  from r group by game_date, stat
),
w as (
  select d.*,
         sum(n_graded)      over win as n_graded_7d,
         sum(model_abs_all) over win as model_abs_all_7d,
         sum(n_compared)    over win as n_compared_7d,
         sum(model_abs_cmp) over win as model_abs_cmp_7d,
         sum(base_abs_cmp)  over win as base_abs_cmp_7d
  from d
  window win as (partition by stat order by game_date range between interval '6 days' preceding and current row)
)
select
  game_date,
  stat,
  n_graded,
  round((model_abs_all / n_graded)::numeric, 3)                          as model_mae,
  n_compared,
  round((model_abs_cmp / nullif(n_compared, 0))::numeric, 3)             as model_mae_compared,
  round((base_abs_cmp / nullif(n_compared, 0))::numeric, 3)              as baseline_mae,
  n_graded_7d,
  round((model_abs_all_7d / n_graded_7d)::numeric, 3)                    as model_mae_7d,
  round((model_abs_cmp_7d / nullif(n_compared_7d, 0))::numeric, 3)       as model_mae_compared_7d,
  round((base_abs_cmp_7d / nullif(n_compared_7d, 0))::numeric, 3)        as baseline_mae_7d
from w;

-- Schedule + line + final score. Line = last snapshot at or before tip, else the closing line.
create view v_games as
with ln as (
  select distinct on (l.game_id) l.game_id, l.spread_home, l.total, l.fetched_at_utc,
         l.fetched_at_utc <= g.tip_utc as pregame
  from game_lines l join games g on g.game_id = l.game_id
  order by l.game_id, (l.fetched_at_utc <= g.tip_utc) desc, l.fetched_at_utc desc
)
select
  g.game_date,
  g.game_id,
  g.season,
  g.season_type,
  g.tip_utc,
  g.away,
  g.home,
  g.away || ' @ ' || g.home                                             as matchup,
  ln.spread_home,
  ln.total,
  case when ln.game_id is null then null when ln.pregame then 'pregame' else 'closing' end as line_type,
  g.away_score,
  g.home_score,
  g.n_ot,
  case when g.home_score is not null then 'final'
       when g.tip_utc > now() then 'scheduled'
       else 'awaiting result' end                                       as status
from games g
left join ln on ln.game_id = g.game_id;

-- One row per job: last success, last attempt, model version, open data-quality issues.
create view v_pipeline_health as
with jobs(job, mode, sort) as (values ('overnight', 'overnight', 1), ('early', 'early', 2), ('morning', 'morning', 3),
                                     ('pre-tip', 'pretip', 4)),
ok as (
  select distinct on (mode) mode, finished_utc, target_date, model_version
  from pipeline_runs where run_kind = 'live' and status = 'ok'
  order by mode, finished_utc desc
),
last as (
  select distinct on (mode) mode, started_utc, status
  from pipeline_runs where run_kind = 'live'
  order by mode, started_utc desc
)
select
  j.job,
  ok.finished_utc                                                      as last_success_utc,
  ok.target_date                                                       as last_success_date,
  round((extract(epoch from now() - ok.finished_utc) / 3600)::numeric, 1) as hours_since_success,
  ok.model_version,
  last.started_utc                                                     as last_run_utc,
  last.status                                                          as last_run_status,
  (select count(*) from data_quality where status = 'open')            as open_dq_issues
from jobs j
left join ok on ok.mode = j.mode
left join last on last.mode = j.mode
order by j.sort;

-- ---------------------------------------------------------------- grants: SELECT on the views only
grant usage on schema public to anon;
grant select on v_projections_latest, v_projection_versions, v_results, v_daily_accuracy, v_games,
  v_pipeline_health to anon;
