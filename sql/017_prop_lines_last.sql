-- Latest stored rows per (game, book, market, player) for the lines collector (nbaprops/lines.py last_stored).
-- Run once in the Supabase SQL editor. Re-runnable. Until it exists the collector reads prop_lines itself.
--
-- Each lines run compares PropLine's answer with each key's latest stored row. Reading every stored row of today's
-- games for that was up to ~6 MB per run (~30 runs a day, growing with every change); this view returns only the latest
-- fetch per key (all its rows, as before). A game_id filter reaches prop_lines' primary key (partition column).
create or replace view prop_lines_last as
select game_id, book, market, propline_player_id, line, over_price, under_price, suspended, fetched_at
from (
  select l.game_id, l.book, l.market, l.propline_player_id, l.line, l.over_price, l.under_price, l.suspended, l.fetched_at,
         max(l.fetched_at) over (partition by l.game_id, l.book, l.market, l.propline_player_id) as last_at
  from prop_lines l
) x
where fetched_at = last_at;

revoke all on prop_lines_last from anon, authenticated;
grant select on prop_lines_last to service_role;
