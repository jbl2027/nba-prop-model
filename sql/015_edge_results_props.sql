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
--   is_final        the version that counts: MORNING only (user 2026-10-28). The record is graded at the morning line
--                   and price, the number bettors can take when we post it (soft morning lines). Props flagged only
--                   pre-tip don't count (still visible with version = 'pre-tip'). Was: pre-tip when present (to
--                   2026-10-27). Applies to every date (it is a view). Edge Results default = scope 'best' and is_final.
--   book_count      books that flagged the prop in that version (scope 'best'; 1 for a book scope).
-- PrizePicks / Underdog rows on edge rule v2 dates (sql/044, 2026-11-18): line_clv / price_clv come from PrizePicks' own
-- line move, else the sportsbook consensus at our line (paired books, flag time vs close), else PrizePicks' goblin /
-- demon on our line (price_clv +-0.001). clv_basis says which; cons_flag_nv / cons_books = flag-time consensus P(our
-- side) at our line and the books paired at close (the tracker compares the live consensus with cons_flag_nv).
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
                            order by coalesce(x.best_play, false) desc,   -- v2: the best-play offer (sql/042)
                                     (x.is_dfs and x.has_book), x.edge_ratio desc nulls last, x.dec desc nulls last,
                                     x.book)                                                       as rn
  from x
),
s as (
  select * from best where rn = 1
  union all
  select x.*, x.book, 1, 1 from x
),
d as (   -- sql/044: DFS rows on v2 dates, CLV from the sportsbook consensus at our line
  select s.*, c.cons_flag_nv, c.cons_clv, c.cons_books, v.variant_dir,
         s.is_dfs and s.edge_rule = 'v2'                                                          as dfs_v2
  from s
  left join lateral (
    select avg(q.fs) as cons_flag_nv, avg(q.cs - q.fs) as cons_clv, count(q.cs) as cons_books
    from (
      select nv_side(f.over_price, f.under_price, s.model_side) as fs,
             (select nv_side(cl.over_price, cl.under_price, s.model_side) from prop_closing_lines cl
              where cl.game_id = s.game_id and cl.player_key = s.player_key and cl.market = s.market
                and cl.book = f.book and cl.line = s.flag_line and not cl.suspended and cl.tip_utc <= now()
              limit 1)                                                         as cs
      from (select distinct on (l.book) l.book, l.line, l.suspended, l.over_price, l.under_price
            from prop_lines l
            where s.is_dfs and s.edge_rule = 'v2' and l.game_id = s.game_id and l.player_key = s.player_key
              and l.market = s.market and l.book not in ('prizepicks', 'underdog') and l.fetched_at <= s.flagged_at
            order by l.book, l.fetched_at desc) f
      where f.line = s.flag_line and not f.suspended
    ) q
    where q.fs is not null
  ) c on true
  left join lateral (
    select case a.variant when 'demon' then case when s.model_side = 'under' then 1 else -1 end
                          when 'goblin' then case when s.model_side = 'over' then 1 else -1 end end as variant_dir
    from (select a.variant, a.fetched_at from prop_alt_lines a
          where s.is_dfs and s.edge_rule = 'v2' and a.game_id = s.game_id and a.book = 'prizepicks'
            and a.kind = 'alternate' and a.player_key = s.player_key and a.market = s.market and a.line = s.flag_line
          union all
          select p.variant, p.fetched_at from prop_alt_pp_last p
          where s.is_dfs and s.edge_rule = 'v2' and p.game_id = s.game_id and p.player_key = s.player_key
            and p.market = s.market and p.line = s.flag_line) a
    join prop_events g on g.game_id = s.game_id
    where a.fetched_at < g.tip_utc and g.tip_utc <= now() and a.variant in ('goblin', 'demon')
    order by a.fetched_at desc limit 1
  ) v on true
),
e as (
  select d.*,
         d.dfs_v2 and d.closing_line is not null and d.closing_line <> d.flag_line                as dfs_line_moved,
         d.dfs_v2 and coalesce(d.cons_books, 0) > 0                                               as dfs_cons,
         d.dfs_v2 and d.variant_dir is not null                                                   as dfs_var
  from d
),
s2 as (
  select e.*,
         case when not e.dfs_v2 or e.dfs_line_moved then e.line_clv
              when e.dfs_cons or e.dfs_var then coalesce(e.line_clv, 0) else e.line_clv end          as line_clv2,
         case when not e.dfs_v2 then e.price_clv
              when e.dfs_line_moved then null
              when e.dfs_cons then round(e.cons_clv::numeric, 3)
              when e.dfs_var then 0.001 * e.variant_dir end                                       as price_clv2,
         case when not e.dfs_v2 then null
              when e.dfs_line_moved then 'line' when e.dfs_cons then 'consensus' when e.dfs_var then 'pp_variant'
              when e.line_clv is not null then 'line' end                                         as clv_basis
  from e
)
select
  game_date, game_id, matchup, player_key, player_name, market, stat, book, version, flagged_at, edge_type, model_side,
  edge_bucket, edge_ratio, prob_edge, projection, confidence, p_play, flag_line, flag_price, closing_line, actual, result,
  profit, line_clv2 as line_clv, price_clv2 as price_clv, scope,
  version = 'morning'                                                                              as is_final,
  book_count, edge_rule, best_play, ev,
  clv_basis, cast(cons_flag_nv as numeric(8, 4)) as cons_flag_nv, cons_books
from s2;

revoke all on v_edge_results_props from anon;
grant select on v_edge_results_props to authenticated;
