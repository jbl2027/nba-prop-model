-- 084: keep the college tables' planner statistics fresh (2026-12-20, user: college write-ups still generic).
-- ncaab_game_detail timed out (8 s API limit) for every SCHEDULED game while finished games took ~0.9 s. Upcoming games
-- read the newest ncaab_team_ratings as_of (written by the ~9 PM run for tomorrow); autoanalyze only runs after ~10% of the
-- table changes (366 rows a day vs ~12k rows = every ~3 days), so that date is missing from the statistics, the planner
-- guesses ~1 row and picks a bad plan. Since ~12/15 the night agent got no matchup_data, and members' matchup pages for
-- upcoming games failed the same way.
-- Fix: analyze now, autoanalyze after every daily load, and a nightly analyze after the ~9 PM ratings write as a backstop.
-- Re-runnable.

analyze public.ncaab_team_ratings;
analyze public.ncaab_games;
analyze public.ncaab_team_games;
analyze public.ncaab_predictions;

alter table public.ncaab_team_ratings set (autovacuum_analyze_scale_factor = 0.0, autovacuum_analyze_threshold = 200);
alter table public.ncaab_games        set (autovacuum_analyze_scale_factor = 0.0, autovacuum_analyze_threshold = 500);
alter table public.ncaab_team_games   set (autovacuum_analyze_scale_factor = 0.0, autovacuum_analyze_threshold = 500);
alter table public.ncaab_predictions  set (autovacuum_analyze_scale_factor = 0.0, autovacuum_analyze_threshold = 200);

-- 02:10 UTC = 9:10 PM EST: after ncaab_model.yml writes tomorrow's ratings (~21:00 ET), before the night agent (~21:30 ET);
-- 14:10 UTC = 9:10 AM EST: around the morning predict (autoanalyze covers the rest).
select cron.unschedule(jobid) from cron.job where jobname = 'nbaprops-ncaab-analyze';
select cron.schedule('nbaprops-ncaab-analyze', '10 2,14 * * *',
  'analyze public.ncaab_team_ratings; analyze public.ncaab_games; analyze public.ncaab_team_games; analyze public.ncaab_predictions;');

-- Check (should be ~1 s for a scheduled game):
--   select ncaab_game_detail((select game_id from ncaab_games where status = 'STATUS_SCHEDULED' order by tip_utc limit 1)) is not null;
