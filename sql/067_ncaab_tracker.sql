-- 067: Picks Tracker tab "CBB ATS" (2026-11-28, user: "add the picks to the tracker tab too so now well have Prop model, 3pm
-- model, and CBB A-T-S model").
-- ncaab_tracked(date) = the posted ATS pick per game for that slate, INCLUDING pending games (members only): same rows as
-- v_public_ncaab_results (sql/066: model spread value plays, the night-before flag when there is one else the 10 AM flag,
-- at the best line when flagged). Paywall (sql/061): Pro / Sharp see every pick; Free sees graded games + the free game
-- (free_ncaab_game). Before launch paywall_tier() = 'sharp' for everyone. Re-runnable. Needs 048, 051, 061, 065.

create or replace function public.ncaab_tracked(p_date date)
returns table (game_date date, game_id text, tip_utc timestamptz, status text, neutral_site boolean,
               home_id text, home_name text, home_abbr text, away_id text, away_name text, away_abbr text,
               side text, pick_team_id text, pick_name text, pick_abbr text, version text, flagged_utc timestamptz,
               pick_line numeric, price int, book text, model_line numeric, edge_points numeric, ev numeric,
               close_line numeric, clv_points numeric, home_score int, away_score int, result text, profit numeric)
language sql stable security definer
set search_path = public, ops, pg_catalog
as $$
  with b as (
    select distinct on (p.game_id) p.*
    from v_ncaab_paper p
    where p.game_date = p_date and p.market = 'spread' and p.rule in ('model', 'model_night')
    order by p.game_id, (p.rule = 'model_night') desc
  ), t as (select paywall_tier() as tier)
  select b.game_date, b.game_id, g.tip_utc, g.status, coalesce(g.neutral_site, false),
         g.home_id, ht.display_name, ht.abbreviation, g.away_id, at.display_name, at.abbreviation,
         b.side,
         case when b.side = 'home' then g.home_id else g.away_id end,
         case when b.side = 'home' then ht.display_name else at.display_name end,
         case when b.side = 'home' then ht.abbreviation else at.abbreviation end,
         case when b.rule = 'model_night' then 'night' else 'morning' end, b.logged_utc,
         round((case when b.side = 'home' then b.line else -b.line end)::numeric, 1),
         b.price, b.book,
         round((case when b.side = 'home' then -b.model_value else b.model_value end)::numeric, 1),
         round(abs(b.edge)::numeric, 1), round(b.ev::numeric, 3),
         round((case when b.side = 'home' then b.close_line else -b.close_line end)::numeric, 1),
         round(b.clv_points::numeric, 1),
         g.home_score, g.away_score,
         case when b.outcome is null then null when b.outcome = 1 then 'win' when b.outcome = -1 then 'loss' else 'push' end,
         round(b.profit::numeric, 3)
  from b cross join t
  join ncaab_games g on g.game_id = b.game_id
  left join ncaab_teams ht on ht.espn_team_id = g.home_id
  left join ncaab_teams at on at.espn_team_id = g.away_id
  where t.tier <> 'free' or b.outcome is not null or b.game_id = free_ncaab_game(p_date)
  order by g.tip_utc, b.game_id
$$;
revoke all on function public.ncaab_tracked(date) from public, anon, authenticated;
grant execute on function public.ncaab_tracked(date) to authenticated, service_role;

-- Check: select * from ncaab_tracked(date '2026-11-28');
