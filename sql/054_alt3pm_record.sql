-- sql/054 (2026-11-20, user): the Tracker page opens to every signed-in member (paid feature later). The alt 3PM view
-- shows a running record, so members get one row per date of R1 paper plays (sql/047): no per-play detail beyond what
-- alt3pm_tracked(date) already gives. Authenticated only. Re-runnable. Needs 047 and 053.
create or replace function public.alt3pm_record()
returns table (game_date date, plays int, graded int, wins int, losses int, units numeric, staked int,
               clv_n int, clv_beat int, avg_ev numeric)
language sql stable
security definer
set search_path = public, ops, pg_catalog
as $$
select v.game_date, count(*)::int,
       count(v.profit)::int,
       count(*) filter (where v.result = 'win')::int,
       count(*) filter (where v.result = 'loss')::int,
       round(coalesce(sum(v.profit), 0), 4),
       count(v.profit)::int,
       count(*) filter (where v.clv_implied is not null and v.clv_implied <> 0)::int,
       count(*) filter (where v.clv_implied > 0)::int,
       round(avg(v.ev), 4)
from v_alt_3pm_plays v
where v.rule = 'r1'
group by v.game_date
order by v.game_date
$$;
revoke all on function public.alt3pm_record() from public, anon;
grant execute on function public.alt3pm_record() to authenticated, service_role;

-- Check: select * from alt3pm_record();
