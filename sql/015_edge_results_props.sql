-- Edge Results once per prop (the Edge Results page). Run in the Supabase SQL editor after 014, and again after
-- re-running 007 (007 drops this view). Re-runnable. Signed-in users only (authenticated), like v_edge_results.
--
-- v_edge_results has one row per flag: every book x every projection version, so one pick at 6 books in both
-- versions counts 11-12 times. v_edge_results_props counts it once:
--   scope = 'best'  one row per prop (game + player + market) and version: the best offer at flag time. A real
--                   sportsbook before PrizePicks / Underdog (DFS-only props still count), then the biggest edge
--                   (projection edges: the best line, lowest for OVER / highest for UNDER; probability edges: line
--                   and price together), then the better price, then book name. Graded at that offer's line and price.
--   scope = <book>  that book's own row per prop and version (the page's book filter: a true per-book record).
--   is_final        the version that counts once per prop within a scope: the FIRST published flag, i.e. morning when
--                   the prop was flagged in the morning, else pre-tip (late edges). Since 2026-10-27 (user): the
--                   morning number is the one bettors can take when we post it, and it beats the close more often
--                   (soft morning lines); before, pre-tip counted when present. Applies to every date (it is a view).
--                   Edge Results default = scope 'best' and is_final.
--   book_count      books that flagged the prop in that version (scope 'best'; 1 for a book scope).
-- Same columns as v_edge_results plus scope, is_final, book_count. Every game date (prior days too) is covered:
-- it is a view over v_edge_results, nothing to backfill.
drop materialized view if exists v_public_summary; -- sql/016 (built on v_edge_results_props / v_clv_daily)
drop view if exists v_public_edge_results;
drop view if exists v_edge_results_props;
create view v_edge_results_props as
with x as not materialized (   -- inlined per use, so a game_date filter reaches v_edge_results
  select r.*,
         case when r.flag_price is null then null when r.flag_price < 0 then 1 + 100.0 / (-r.flag_price)
              else 1 + r.flag_price / 100.0 end                                                    as dec,
         r.book in ('prizepicks', 'underdog')                                                      as is_dfs,
         bool_or(r.book not in ('prizepicks', 'underdog'))
           over (partition by r.game_date, r.game_id, r.player_key, r.market, r.version)           as has_book,
         count(*) over (partition by r.game_date, r.game_id, r.player_key, r.market, r.version)    as n_books
  from v_edge_results r
),
best as (
  select x.*, 'best' as scope, x.n_books as book_count,
         row_number() over (partition by x.game_date, x.game_id, x.player_key, x.market, x.version
                            order by (x.is_dfs and x.has_book), x.edge_ratio desc nulls last, x.dec desc nulls last,
                                     x.book)                                                       as rn
  from x
),
s as (
  select * from best where rn = 1
  union all
  select x.*, x.book, 1, 1 from x
)
select
  game_date, game_id, matchup, player_key, player_name, market, stat, book, version, flagged_at, edge_type, model_side,
  edge_bucket, edge_ratio, prob_edge, projection, confidence, p_play, flag_line, flag_price, closing_line, actual, result,
  profit, line_clv, price_clv, scope,
  version = case when bool_or(version = 'morning') over (partition by game_date, game_id, player_key, market, scope)
                 then 'morning' else 'pre-tip' end                                                 as is_final,
  book_count
from s;

revoke all on v_edge_results_props from anon;
grant select on v_edge_results_props to authenticated;
