-- 050: NCAAB board for signed-in members (2026-11-19, user): game lines move behind sign-in (Edges -> NCAAB); the public
-- /college-basketball page keeps only SEO text + the power rankings teaser (v_public_ncaab_ratings stays anon).
-- v_ncaab_board = v_public_ncaab_games + "Value": the paper-tracking rule (ncaab_rule_config, sql/048) applied to the
-- CURRENT market line: expected points vs the line = a + w x (model - market), win probability Phi(|edge| / sd), value
-- when the expected return at -110 >= ev_min. Same math as ops.ncaab_paper_log (which logs the 10 AM line).
-- Re-runnable. Needs 049.

create or replace function public.ncaab_norm_cdf(x double precision)
returns double precision language sql immutable as $$
  select case when x is null then null else
    0.5 * (1 + sign(x) * (1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t
                              * exp(-(x * x / 2)))) end
  from (select 1 / (1 + 0.3275911 * abs(x) / sqrt(2)) as t) z
$$;
revoke all on function public.ncaab_norm_cdf(double precision) from public, anon;
grant execute on function public.ncaab_norm_cdf(double precision) to authenticated, service_role;

create or replace view public.v_ncaab_board as
with cs as (select * from ncaab_rule_config where market = 'spread'),
ct as (select * from ncaab_rule_config where market = 'total'),
b as (
  select g.*,
         cs.a + cs.w * (g.market_spread - g.model_spread) as spread_edge,     -- expected home margin vs the home line
         ct.a + ct.w * (g.model_total - g.market_total) as total_edge,        -- expected points vs the total
         cs.sd as s_sd, cs.ev_min as s_min, ct.sd as t_sd, ct.ev_min as t_min
  from v_public_ncaab_games g cross join cs cross join ct
),
p as (
  select b.*,
         public.ncaab_norm_cdf(abs(b.spread_edge) / b.s_sd) as spread_p,
         public.ncaab_norm_cdf(abs(b.total_edge) / b.t_sd) as total_p
  from b
)
select p.game_id, p.game_date, p.tip_utc, p.neutral_site, p.status, p.home_score, p.away_score,
       p.home_id, p.home_name, p.home_abbr, p.away_id, p.away_name, p.away_abbr,
       p.model_spread, p.model_total, p.market_spread, p.market_total, p.books, p.model_at,
       round(p.spread_edge::numeric, 2) as spread_edge,
       round((p.spread_p * (1 + 100.0 / 110) - 1)::numeric, 4) as spread_ev,
       case when p.market_spread is not null and p.spread_p * (1 + 100.0 / 110) - 1 >= p.s_min
            then (case when p.spread_edge > 0 then 'home' else 'away' end) end as spread_value,
       round(p.total_edge::numeric, 2) as total_edge,
       round((p.total_p * (1 + 100.0 / 110) - 1)::numeric, 4) as total_ev,
       case when p.market_total is not null and p.total_p * (1 + 100.0 / 110) - 1 >= p.t_min
            then (case when p.total_edge > 0 then 'over' else 'under' end) end as total_value
from p;

revoke all on public.v_public_ncaab_games, public.v_ncaab_board from public, anon;
grant select on public.v_public_ncaab_games, public.v_ncaab_board to authenticated, service_role;
