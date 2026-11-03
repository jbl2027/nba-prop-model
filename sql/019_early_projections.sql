-- Early projections: a third live version, made right after the overnight ingest (from 3 AM ET), so the slate has
-- projections before the 10 AM morning run. Run in the Supabase SQL editor AFTER re-running 011 (lines from 7 AM ET)
-- and after 018. Re-runnable.
--
-- The pipeline side needs nothing here: scripts/daily.py --mode auto runs 'early' from 03:00-09:44 ET once overnight
-- has succeeded, and stores it in projections with mode 'early'. v_projection_versions / v_projections_latest show it
-- (version 'early') until morning replaces it. Edges: the Edges page compares the latest version with the current line,
-- so early projections show edges as soon as lines are in; tracked flags (Edge Results, CLV) stay morning / pre-tip.
--
-- 1. v_pipeline_health and v_last_updated know the early job (same columns; sql/003 and sql/018 match).
-- 2. ops.daily_tick(): GitHub cron is often 1-4 h late, so pg_cron dispatches daily.yml (mode auto) at 3:20, 4:20,
--    5:20 and 6:20 AM ET until today's early run has succeeded (same Vault PAT as the lines scheduler: Actions
--    read/write on this repo). A dispatch with nothing due exits in seconds.
--    Check it:  select * from ops.daily_dispatch_status order by dispatched_utc desc limit 10;  (HTTP 204 = dispatched)

-- ---------------------------------------------------------------- 1. views
create or replace view v_pipeline_health with (security_invoker = true) as   -- admin-only (auth-setup.sql)
with jobs(job, mode, sort) as (values ('overnight', 'overnight', 1), ('early', 'early', 2), ('morning', 'morning', 3),
                                     ('pre-tip', 'pretip', 4)),
ok as (
  select distinct on (mode) mode, finished_utc, target_date, model_version
  from pipeline_runs where run_kind = 'live' and status = 'ok'
  order by mode, finished_utc desc
),
last as (
  select distinct on (mode) mode, started_utc, status
  from pipeline_runs where run_kind = 'live'
  order by mode, started_utc desc
)
select
  j.job,
  ok.finished_utc                                                      as last_success_utc,
  ok.target_date                                                       as last_success_date,
  round((extract(epoch from now() - ok.finished_utc) / 3600)::numeric, 1) as hours_since_success,
  ok.model_version,
  last.started_utc                                                     as last_run_utc,
  last.status                                                          as last_run_status,
  (select count(*) from data_quality where status = 'open')            as open_dq_issues
from jobs j
left join ok on ok.mode = j.mode
left join last on last.mode = j.mode
order by j.sort;
revoke all on v_pipeline_health from anon;
grant select on v_pipeline_health to authenticated;

create or replace view public.v_last_updated as
with p as (
  select target_date as game_date, max(finished_utc) as projections_at,
         (array_agg(mode order by finished_utc desc))[1] as projections_version
  from pipeline_runs
  where run_kind = 'live' and mode in ('early', 'morning', 'pretip') and status in ('ok', 'partial') and finished_utc is not null
  group by target_date
),
l as (
  select et_date as game_date, max(finished_utc) as lines_checked_at
  from prop_runs
  where status = 'ok' and finished_utc is not null
  group by et_date
),
s as (
  select d as game_date, max(r.started_utc + r.ms * interval '1 millisecond') as edges_refreshed_at
  from store_refresh_runs r, unnest(r.dates) d
  group by d
)
select game_date, p.projections_at, case p.projections_version when 'pretip' then 'pre-tip' else p.projections_version end
         as projections_version,
       l.lines_checked_at, s.edges_refreshed_at
from p full join l using (game_date) full join s using (game_date);
revoke all on public.v_last_updated from anon;
grant select on public.v_last_updated to authenticated;

-- ---------------------------------------------------------------- 2. early dispatch of daily.yml
create table if not exists ops.daily_dispatches (    -- one row per dispatch slot per ET date (dedupe + log)
  et_date        date not null,
  reason         text not null,                      -- 'early 04:20'
  dispatched_utc timestamptz not null,
  request_id     bigint,                             -- pg_net request id of the GitHub call
  primary key (et_date, reason)
);
revoke all on ops.daily_dispatches from public, anon, authenticated;

create or replace function ops.daily_tick(p_now timestamptz default now(), p_dry_run boolean default false)
returns text
language plpgsql
set search_path = ops, pg_catalog
as $$
declare
  et  timestamp := p_now at time zone 'America/New_York';
  d   date := et::date;
  h   int := extract(hour from et)::int;
  why text := format('early %s:20', lpad(h::text, 2, '0'));
  pat text;
  rid bigint;
begin
  if h not between 3 and 6 then
    return null;
  end if;
  if exists (select 1 from public.pipeline_runs where target_date = d and mode = 'early' and run_kind = 'live'
             and status = 'ok')
     or exists (select 1 from ops.daily_dispatches where et_date = d and reason = why) then
    return null;
  end if;
  if p_dry_run then
    return why;
  end if;
  select decrypted_secret into pat from vault.decrypted_secrets where name = 'github_lines_pat';
  if pat is null then
    raise warning 'ops.daily_tick: Vault secret github_lines_pat missing; nothing dispatched';
    return null;
  end if;
  rid := net.http_post(
    url := 'https://api.github.com/repos/jbl2027/nba-prop-model/actions/workflows/daily.yml/dispatches',
    body := jsonb_build_object('ref', 'main', 'inputs', jsonb_build_object('mode', 'auto')),
    headers := jsonb_build_object('Authorization', 'Bearer ' || pat, 'Accept', 'application/vnd.github+json',
                                  'X-GitHub-Api-Version', '2022-11-28', 'Content-Type', 'application/json',
                                  'User-Agent', 'nbaprops-daily-scheduler'),
    timeout_milliseconds := 10000);
  insert into ops.daily_dispatches values (d, why, p_now, rid) on conflict do nothing;
  delete from ops.daily_dispatches where et_date < d - 30;
  return why;
end;
$$;
revoke all on function ops.daily_tick(timestamptz, boolean) from public, anon, authenticated;

create or replace view ops.daily_dispatch_status as
select d.et_date, d.reason, d.dispatched_utc, d.dispatched_utc at time zone 'America/New_York' as dispatched_et,
       d.request_id, h.status_code, h.timed_out, h.error_msg
from ops.daily_dispatches d
left join net._http_response h on h.id = d.request_id;
revoke all on ops.daily_dispatch_status from public, anon, authenticated;

select cron.schedule('nbaprops-daily-dispatch', '20 * * * *', 'select ops.daily_tick()');
