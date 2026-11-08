-- 031: Monte Carlo ranges for the site (M8 go-live, 2026-11-07). Signed-in users only (authenticated), like v_edges.
-- Run after 008 (projection_dists). Re-runnable.
--
-- v_player_dists: one row per player-game x stat from the LATEST live projection version made before tip (same version
-- the Today / Edges pages show): the simulation's p10 / p25 / median / p75 / p90 and mean, conditional on playing.
-- These ranges are calibrated (2023-24 test: 80% of outcomes inside p10-p90 for every stat, reports/m8_simulation.md).
-- The "% to hit" at a sportsbook line is NOT here: it comes from v_edges.model_p_over / model_p_under, which blend the
-- simulation with that book's no-vig price (sql/007; the raw simulation alone is overconfident at book lines).
create or replace view v_player_dists as
with p as (
  select p.*, row_number() over (partition by p.game_id, p.player_key order by p.asof_utc desc) as rn
  from projections p
  where p.run_kind = 'live' and p.asof_utc < p.tip_utc
)
select p.game_date, p.game_id, p.tip_utc, p.team, p.opp, p.is_home, p.player_key, p.player_name, p.p_play,
       p.confidence, p.mode as projection_version, p.asof_utc, s.stat,
       d.q[(s.i - 1) * 5 + 1] as p10, d.q[(s.i - 1) * 5 + 2] as p25, d.q[(s.i - 1) * 5 + 3] as p50,
       d.q[(s.i - 1) * 5 + 4] as p75, d.q[(s.i - 1) * 5 + 5] as p90, d.mean_x10[s.i] / 10.0 as mean
from p
join projection_dists d on d.run_id = p.run_id and d.game_id = p.game_id and d.player_key = p.player_key
cross join (select * from (values (1, 'min'), (2, 'pts'), (3, 'reb'), (4, 'ast'), (5, 'fg3m'), (6, 'stl'), (7, 'blk'),
                                  (8, 'tov'), (9, 'pra'), (10, 'pr'), (11, 'pa'), (12, 'ra')) v(i, stat)) s
where p.rn = 1;

revoke all on v_player_dists from public, anon;
grant select on v_player_dists to authenticated;
