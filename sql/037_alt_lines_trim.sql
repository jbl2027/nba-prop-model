-- 037: keep only 3PM alt lines after a game day (2026-11-13, user: prop_alt_lines was ~900 MB of the 1.3 GB database).
-- Non-3PM alt lines (pts, reb, ast, pra, pr, pa, ra) are still collected, because today's alt-line parlay builds from the
-- current ladders (prop_alt_lines_last), but they are deleted once their game date is more than a day old. 3PM alt lines
-- are kept (alt 3PM tracking, sql/036; the weekly prune still archives their price-only ticks after 14 days).
-- Runs in Supabase (pg_cron daily 09:30 UTC, no Actions minutes), one game per statement so no single delete is huge.
-- Re-runnable. Backlog from the SQL editor (it stops a query after ~1 min and a call is one transaction): run
-- `select ops.alt_lines_trim(1, 10);` (10 games per call) until it says 0 games, then once, on its own,
-- `vacuum full public.prop_alt_lines;` (a plain delete frees the space inside Postgres; VACUUM FULL gives it to the disk).

drop function if exists ops.alt_lines_trim(int);
create or replace function ops.alt_lines_trim(p_keep_days int default 1, p_max_games int default null)
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  g record;
  n bigint;
  total bigint := 0;
  games int := 0;
begin
  for g in
    select x.game_id                                        -- via games + the alt-lines primary key (game_id first):
    from games x                                            -- no scan of the whole table per call
    where x.game_date < (now() at time zone 'America/New_York')::date - p_keep_days
      and exists (select 1 from prop_alt_lines a where a.game_id = x.game_id and a.market <> 'fg3m')
    order by x.game_date
    limit p_max_games
  loop
    delete from prop_alt_lines where game_id = g.game_id and market <> 'fg3m';
    get diagnostics n = row_count;
    total := total + n;
    games := games + 1;
  end loop;
  return format('deleted %s non-3PM alt-line rows from %s games', total, games);
end;
$$;
revoke all on function ops.alt_lines_trim(int, int) from public, anon, authenticated;

select cron.schedule('nbaprops-alt-lines-trim', '30 9 * * *', 'select ops.alt_lines_trim()');
