-- 033: distribution curve for the site (2026-11-08, user: "a distribution curve instead of the weird line").
-- Recreates v_player_dists (sql/031) with one more column, pmf: the simulated probability of every outcome,
-- [{"x": value, "p": probability}, ...] for the values the simulation gives more than ~0.1% (the stored survival
-- window of sql/008: P(X = k) = S(k) - S(k + 1), S past the window = 0). Probabilities of the RAW simulation (the
-- shape); the "% to hit" at a book line stays v_edges.model_p_* (blended with the market, sql/007). Run after 031.
-- create or replace keeps the grants (authenticated only); columns only added at the end. Re-runnable.
create or replace view v_player_dists as
with p as (
  select p.*, row_number() over (partition by p.game_id, p.player_key order by p.asof_utc desc) as rn
  from projections p
  where p.run_kind = 'live' and p.asof_utc < p.tip_utc
)
select p.game_date, p.game_id, p.tip_utc, p.team, p.opp, p.is_home, p.player_key, p.player_name, p.p_play,
       p.confidence, p.mode as projection_version, p.asof_utc, s.stat,
       d.q[(s.i - 1) * 5 + 1] as p10, d.q[(s.i - 1) * 5 + 2] as p25, d.q[(s.i - 1) * 5 + 3] as p50,
       d.q[(s.i - 1) * 5 + 4] as p75, d.q[(s.i - 1) * 5 + 5] as p90, d.mean_x10[s.i] / 10.0 as mean,
       (select jsonb_agg(jsonb_build_object(
                 'x', d.sf_lo[s.i] + j,
                 'p', round(((d.sf[d.sf_off[s.i] + j + 1]
                              - case when j + 1 < d.sf_n[s.i] then d.sf[d.sf_off[s.i] + j + 2] else 0 end)
                             / 10000.0)::numeric, 4))
               order by j)
        from generate_series(0, d.sf_n[s.i] - 1) j)                                       as pmf
from p
join projection_dists d on d.run_id = p.run_id and d.game_id = p.game_id and d.player_key = p.player_key
cross join (select * from (values (1, 'min'), (2, 'pts'), (3, 'reb'), (4, 'ast'), (5, 'fg3m'), (6, 'stl'), (7, 'blk'),
                                  (8, 'tov'), (9, 'pra'), (10, 'pr'), (11, 'pa'), (12, 'ra')) v(i, stat)) s
where p.rn = 1;

revoke all on v_player_dists from public, anon;
grant select on v_player_dists to authenticated;
