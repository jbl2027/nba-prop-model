-- 043: public launch of edge rule v2 (user 2026-11-18). Run in the Supabase SQL editor BEFORE live_from is set, then
-- re-run 027 (daily props from the archive + live), 016 (backtest / live periods) and 034 (X Studio stats, best plays).
-- Order: 043, 016, 027, 034, 032. Re-runnable.
--
-- public_from = the first slate the new rule is published live (2026-11-19). live_from (sql/042) = 2026-11-08: the site's
-- record shows best plays from the Monte Carlo start; 11/8-11/18 are a BACKTEST of the new rule on the lines we had at
-- each morning run (never posted at the time), labelled as such on the site and in posts. The daily public top 10 pages
-- (/props/<date>) keep the picks we actually posted (v1) for dates before public_from: frozen here, graded from `grades`.
alter table edge_rule_config add column if not exists public_from date;
update edge_rule_config set public_from = date '2026-11-19' where id = 1 and public_from is null;

do $$
begin
  if to_regclass('public.public_daily_props_archive') is null
     and exists (select 1 from edge_rule_config where id = 1 and live_from is not null) then
    raise exception 'run 043 before setting edge_rule_config.live_from (the archive must hold the v1 picks)';
  end if;
end $$;

-- the posted v1 top 10 per date before public_from (same rules as sql/027, plus player_key for grading)
create table if not exists public_daily_props_archive as
with c as (
  select r.*, g.tip_utc,
         row_number() over (partition by r.game_date, r.player_key order by r.edge_ratio desc nulls last, r.market) as per_player
  from v_edge_results_props r
  join games g on g.game_id = r.game_id
  where r.scope = 'best' and r.is_final
    and r.book not in ('prizepicks', 'underdog')
    and r.edge_ratio >= 1 and r.edge_ratio <= 4
    and coalesce(r.p_play, 1) >= 0.9
    and coalesce(r.confidence, 'normal') <> 'low'
    and g.season_type in ('regular', 'playin', 'playoffs')
    and r.game_date < date '2026-11-19'
),
ranked as (
  select c.*, row_number() over (partition by c.game_date order by c.edge_ratio desc, c.player_name) as rank
  from c where c.per_player = 1
)
select game_date, rank::int as rank, game_id, tip_utc, matchup, player_key, player_name, market, stat, model_side as side,
       book, flag_line as line, flag_price as price, projection, round(edge_ratio::numeric, 2) as edge_ratio, flagged_at,
       closing_line, line_clv
from ranked where rank <= 10;
alter table public_daily_props_archive enable row level security;
revoke all on public_daily_props_archive from anon, authenticated;
