-- 078: Fair Odds Calculator free for every signed-in member (2026-12-12, user: sign-ups fell after the paywall; the
-- calculator, Player Research and Rankings & Scouting Reports are the free-account hook).
-- The calculator needs every book's MAIN line for the one player picked. It read them from v_edges, which free accounts
-- only see for the day's 2-3 free props (sql/061). This returns the sportsbook lines for ONE player today and nothing
-- else: no model probability, edge flag, EV or best-play tag (the calculator computes its own number for the line typed).
-- v_edges stays gated. Re-runnable. Rollback: drop function public.player_lines_today(text); the site falls back to v_edges.

create or replace function public.player_lines_today(p_player_key text)
returns table (game_id text, player_key text, player_name text, matchup text, tip_utc timestamptz, market text,
               book text, line real, over_price int, under_price int, suspended boolean, line_fetched_at timestamptz)
language sql stable security definer
set search_path = public, pg_catalog
as $$
  select e.game_id::text, e.player_key::text, e.player_name::text, e.matchup::text, e.tip_utc, e.market::text,
         e.book::text, e.line::real, e.over_price::int, e.under_price::int, e.suspended, e.line_fetched_at
  from store_edges e
  where e.game_date = (now() at time zone 'America/New_York')::date
    and e.player_key::text = p_player_key
    and auth.uid() is not null                    -- signed-in members only (any tier)
$$;
revoke all on function public.player_lines_today(text) from public, anon;
grant execute on function public.player_lines_today(text) to authenticated, service_role;

-- check (SQL editor has no auth.uid(): expect 0 rows here, rows on the site):
--   select count(*) from player_lines_today('1630581');
