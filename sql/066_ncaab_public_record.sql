-- 066: public NCAAB spread record + CLV (2026-11-28, user: "lets create a similar edge results page and CLV page for CBB ...
-- just for the A-T-S model ... posted night before or whenever we get best prices and make sure best lines are used ...
-- since weve been keeping track of spread w/l thats when the chart should start").
--
-- v_public_ncaab_results  one row per game the ATS model flagged, graded games only (never a pending pick: game lines stay
--                         members-only until tip). The posted version counts: the NIGHT-BEFORE flag ('model_night', from the
--                         11/29 slate on) when there is one, else the 10 AM flag ('model'). Each is graded at the best real
--                         line for our side across books at the time it was flagged, at that book's price (sql/051).
--                         CLV = points vs Pinnacle's last pre-tip line. Starts 2026-11-21 (first paper spread results).
--                         Openers ('model_open') and the 3P luck rule are research rules, not counted.
-- Anon + authenticated (the site's Edge Results / CLV pages, NCAAB option). Re-runnable. Needs 048, 051, 065.

create or replace view public.v_public_ncaab_results as
with b as (
  select distinct on (p.game_id) p.*
  from v_ncaab_paper p
  where p.market = 'spread' and p.rule in ('model', 'model_night') and p.game_date >= date '2026-11-21'
  order by p.game_id, (p.rule = 'model_night') desc
)
select b.game_date, b.game_id, g.tip_utc, coalesce(g.neutral_site, false) as neutral_site,
       g.home_id, ht.display_name as home_name, ht.abbreviation as home_abbr,
       g.away_id, at.display_name as away_name, at.abbreviation as away_abbr,
       b.side,
       case when b.side = 'home' then g.home_id else g.away_id end as pick_team_id,
       case when b.side = 'home' then ht.display_name else at.display_name end as pick_name,
       case when b.side = 'home' then ht.abbreviation else at.abbreviation end as pick_abbr,
       case when b.rule = 'model_night' then 'night' else 'morning' end as version,
       b.logged_utc as flagged_utc,
       round((case when b.side = 'home' then b.line else -b.line end)::numeric, 1) as pick_line,      -- our team's line
       b.price, b.book, b.n_books,
       round((case when b.side = 'home' then -b.model_value else b.model_value end)::numeric, 1) as model_line,
       round(abs(b.edge)::numeric, 1) as edge_points,
       round(b.p::numeric, 3) as model_p, round(b.ev::numeric, 3) as ev,
       round((case when b.side = 'home' then b.close_line else -b.close_line end)::numeric, 1) as close_line,
       round(b.clv_points::numeric, 1) as clv_points,
       g.home_score, g.away_score,
       case b.outcome when 1 then 'win' when -1 then 'loss' else 'push' end as result,
       round(b.profit::numeric, 3) as profit
from b
join ncaab_games g on g.game_id = b.game_id
left join ncaab_teams ht on ht.espn_team_id = g.home_id
left join ncaab_teams at on at.espn_team_id = g.away_id
where g.status = 'STATUS_FINAL' and b.outcome is not null;

revoke all on public.v_public_ncaab_results from public, anon, authenticated;
grant select on public.v_public_ncaab_results to anon, authenticated, service_role;

-- Check:
-- select version, count(*), count(*) filter (where result = 'win') w, count(*) filter (where result = 'loss') l,
--        round(sum(profit), 2) units, round(avg(clv_points), 2) clv, round(100.0 * avg((clv_points > 0)::int), 0) beat
-- from v_public_ncaab_results group by 1;
