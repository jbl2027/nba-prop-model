-- 069: night college post fix (2026-11-28). The night shortlist (content.py ncaab-night, sql/065) reads v_ncaab_board for
-- TOMORROW, but v_public_ncaab_games only kept yesterday + today, so the night run always found 0 candidates.
-- Tomorrow's games are added for the service role only: the members' board and the paywalled views are unchanged
-- (the site's college board would otherwise list tomorrow's value plays under yesterday's results).
-- Same columns as 051, so create or replace keeps v_ncaab_board / v_ncaab_board_m and their grants. Re-runnable.
-- Re-run after 051 (051 drops and recreates this view).
create or replace view public.v_public_ncaab_games as
with d as (select (now() at time zone 'America/New_York')::date as today),
g as (
  select g.*, p.model_margin, p.model_total, p.created_utc as model_at
  from ncaab_predictions p join ncaab_games g on g.game_id = p.game_id, d
  where p.game_date between d.today - 1 and d.today
     or (p.game_date = d.today + 1 and (select auth.role()) = 'service_role')   -- 069: tomorrow, for the night college post only
),
ev as (
  select e.propline_event_id, g.game_id, g.tip_utc, (x.espn_team_id = g.away_id) as flip
  from ncaab_events e join g on g.game_id = e.game_id
  left join ncaab_team_xwalk x on x.propline_name = e.home_team
),
l as (
  select distinct on (ev.game_id, l.book, l.market) ev.game_id, l.market, l.book, l.suspended,
         case when l.market = 'spread' and ev.flip then -l.line else l.line end as line,
         case when ev.flip then l.price_b else l.price_a end as pa_,     -- spread: home price; total: over price
         case when ev.flip then l.price_a else l.price_b end as pb_,     -- spread: away price; total: under price
         ev.flip
  from ncaab_lines l join ev on ev.propline_event_id = l.propline_event_id
  where l.market in ('spread', 'total') and l.line is not null and l.fetched_at < ev.tip_utc
    and l.book in ('betonlineag', 'betrivers', 'bovada', 'draftkings', 'fanatics', 'fanduel', 'pinnacle', 'thescorebet')
  order by ev.game_id, l.book, l.market, l.fetched_at desc
),
l2 as (   -- totals: price_a / price_b are over / under, never flipped
  select game_id, market, book, line, suspended,
         case when market = 'total' and flip then pb_ else pa_ end as p_home_over,
         case when market = 'total' and flip then pa_ else pb_ end as p_away_under
  from l where not suspended
),
mk as (
  select game_id,
         percentile_cont(0.5) within group (order by line) filter (where market = 'spread') as mid_spread,
         percentile_disc(0.5) within group (order by line) filter (where market = 'spread') as market_spread,
         percentile_cont(0.5) within group (order by line) filter (where market = 'total') as mid_total,
         percentile_disc(0.5) within group (order by line) filter (where market = 'total') as market_total,
         count(distinct book) as books
  from l2 group by game_id
),
bh as (select distinct on (game_id) game_id, line, book, p_home_over as price from l2 where market = 'spread'
       order by game_id, line desc, p_home_over desc nulls last, book),            -- home: the most points / least laid
ba as (select distinct on (game_id) game_id, line, book, p_away_under as price from l2 where market = 'spread'
       order by game_id, line asc, p_away_under desc nulls last, book),            -- away: lowest home line = most for away
bo as (select distinct on (game_id) game_id, line, book, p_home_over as price from l2 where market = 'total'
       order by game_id, line asc, p_home_over desc nulls last, book),             -- over: lowest total
bu as (select distinct on (game_id) game_id, line, book, p_away_under as price from l2 where market = 'total'
       order by game_id, line desc, p_away_under desc nulls last, book)            -- under: highest total
select g.game_id, g.game_date, g.tip_utc, g.neutral_site, g.status, g.home_score, g.away_score,
       g.home_id, ht.display_name as home_name, ht.abbreviation as home_abbr,
       g.away_id, at.display_name as away_name, at.abbreviation as away_abbr,
       round((-g.model_margin)::numeric, 1) as model_spread,
       round(g.model_total::numeric, 1) as model_total,
       mk.market_spread::numeric as market_spread,                    -- a real line (the middle book's number)
       mk.market_total::numeric as market_total,
       mk.books, g.model_at,
       mk.mid_spread, mk.mid_total,                                  -- continuous middle: the Value rule's input
       bh.line::numeric as best_home_line, bh.book as best_home_book, bh.price as best_home_price,
       ba.line::numeric as best_away_line, ba.book as best_away_book, ba.price as best_away_price,
       bo.line::numeric as best_over_line, bo.book as best_over_book, bo.price as best_over_price,
       bu.line::numeric as best_under_line, bu.book as best_under_book, bu.price as best_under_price
from g
left join mk on mk.game_id = g.game_id
left join bh on bh.game_id = g.game_id left join ba on ba.game_id = g.game_id
left join bo on bo.game_id = g.game_id left join bu on bu.game_id = g.game_id
left join ncaab_teams ht on ht.espn_team_id = g.home_id
left join ncaab_teams at on at.espn_team_id = g.away_id;
