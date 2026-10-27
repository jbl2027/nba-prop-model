-- Supabase dispatches every live daily.yml run, not just early (GitHub cron skipped the 10:17 and 11:17 ET morning runs
-- on 2026-10-27, so the content shortlist / agent / picks had nothing to work with). Run in the Supabase SQL editor
-- after 019 and 021. Re-runnable. daily.yml itself is unchanged: each dispatch is `mode auto`, which runs whatever is due
-- and not yet ok (a dispatch with nothing due exits in seconds); GitHub's own cron stays on as a backup.
--
-- ops.daily_tick, now every 15 minutes, dispatches daily.yml until that run is `ok` for today:
--   early    03:20 - 06:50 ET   (as before, 019)
--   morning  09:50 - 11:50 ET
--   pretip   17:05 - 18:35 ET
-- One dispatch per 15-minute slot; a run still in progress isn't re-dispatched within 30 minutes (Actions concurrency
-- would queue it anyway).
-- Also: content_agent_shortlist returns picks_recorded (true once today's picks exist) so a late agent run stops early.
-- Check it:  select * from ops.daily_dispatch_status order by dispatched_utc desc limit 20;

create or replace function ops.daily_tick(p_now timestamptz default now(), p_dry_run boolean default false)
returns text
language plpgsql
set search_path = ops, pg_catalog
as $$
declare
  et   timestamp := p_now at time zone 'America/New_York';
  d    date := et::date;
  t    time := et::time;
  slot text := to_char(date_trunc('hour', et) + floor(extract(minute from et) / 15) * interval '15 min', 'HH24:MI');
  v_mode text;
  why  text;
  pat  text;
  rid  bigint;
begin
  v_mode := case when t between '03:20' and '06:50' then 'early'
               when t between '09:50' and '11:50' then 'morning'
               when t between '17:05' and '18:35' then 'pretip' end;
  if v_mode is null then
    return null;
  end if;
  why := v_mode || ' ' || slot;
  if exists (select 1 from public.pipeline_runs where target_date = d and pipeline_runs.mode = v_mode
             and run_kind = 'live' and status = 'ok')
     or exists (select 1 from ops.daily_dispatches where et_date = d and reason = why)
     or exists (select 1 from ops.daily_dispatches where et_date = d and reason like v_mode || ' %'
                and dispatched_utc > p_now - interval '30 minutes') then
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

-- every 15 minutes (replaces 019's hourly :20 schedule; same job name)
select cron.unschedule('nbaprops-daily-dispatch') where exists (select 1 from cron.job where jobname = 'nbaprops-daily-dispatch');
select cron.schedule('nbaprops-daily-dispatch', '5,20,35,50 * * * *', 'select ops.daily_tick()');

-- the agent's shortlist read also says whether today's picks are already recorded
create or replace function public.content_agent_shortlist(p_token text, p_date date)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_catalog
as $$
declare
  ok boolean;
  s  jsonb;
begin
  select p_token is not null and p_token = decrypted_secret into ok
  from vault.decrypted_secrets where name = 'content_agent_token';
  if not coalesce(ok, false) then
    raise exception 'invalid token';
  end if;
  select jsonb_build_object('post_date', post_date, 'version', version, 'created_at', created_at, 'candidates', candidates,
                            'picks_recorded', exists (select 1 from content_picks where pick_date = p_date))
  into s from content_shortlists where post_date = p_date;
  return s;                                          -- null: shortlist not built yet (retry later)
end;
$$;
revoke all on function public.content_agent_shortlist(text, date) from public;
grant execute on function public.content_agent_shortlist(text, date) to anon, authenticated, service_role;
