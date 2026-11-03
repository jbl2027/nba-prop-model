-- Supabase-side scheduler for lines.yml (pg_cron + pg_net + Vault). Run once in the Supabase SQL editor, AFTER the
-- GitHub token is in Vault (docs/LINES_SCHEDULER.md, step 2). Re-runnable: replaces its own objects and job only.
--
-- Every 5 min (:02, :07, ... :57) pg_cron runs ops.lines_tick(), which dispatches lines.yml on main through the
-- GitHub API when, between 7:00 AM and 11:00 PM ET (7 AM since sql/019: lines for the early projections):
--   (a) slot:   it is a :07 / :37 slot (first tick in minutes 7-11 / 37-41), once per slot, and a game is still
--               to tip today (or today's schedule is not known yet);
--   (b) pretip: a game tips in 8-13 min, once per tip time (games tipping together share one dispatch).
-- Today's tips come from the ESPN scoreboard (free), fetched by pg_net from 6:30 AM ET at most every 30 min; pg_net
-- is asynchronous, so a response is parsed on the next tick. GitHub's own lines.yml cron stays on as a backup; the
-- collector skips a game snapshotted < 10 min ago, so overlapping dispatches spend no PropLine quota.
-- Everything lives in schema ops, which PostgREST does not expose; anon / authenticated get nothing.
-- Check it:  select * from ops.lines_dispatch_status order by dispatched_utc desc limit 20;  (HTTP 204 = dispatched)

create extension if not exists pg_cron with schema pg_catalog;
create extension if not exists pg_net with schema extensions;

create schema if not exists ops;
revoke all on schema ops from public, anon, authenticated;

create table if not exists ops.lines_fetches (      -- ESPN scoreboard requests (pg_net request ids)
  request_id    bigint primary key,
  et_date       date not null,
  requested_utc timestamptz not null,
  status_code   int,                                -- filled when parsed
  parsed_utc    timestamptz
);
create table if not exists ops.lines_schedule (     -- today's games from the last parsed scoreboard
  et_date       date not null,
  game_id       text not null,                      -- ESPN event id
  tip_utc       timestamptz not null,
  completed     boolean not null,
  refreshed_utc timestamptz not null,
  primary key (et_date, game_id)
);
create table if not exists ops.lines_dispatches (   -- one row per dispatch reason per ET date (dedupe + log)
  et_date        date not null,
  reason         text not null,                     -- 'slot 13:30' | 'pretip 19:00'
  dispatched_utc timestamptz not null,
  request_id     bigint,                            -- pg_net request id of the GitHub call
  primary key (et_date, reason)
);
revoke all on all tables in schema ops from public, anon, authenticated;

create or replace function ops.lines_tick(p_now timestamptz default now(), p_dry_run boolean default false)
returns text[]
language plpgsql
set search_path = ops, pg_catalog
as $$
declare
  et        timestamp := p_now at time zone 'America/New_York';
  d         date := et::date;
  mm        int := extract(minute from et)::int;
  known     boolean;
  open_tips int;
  r         record;
  reasons   text[] := '{}';
  why       text;
  pat       text;
  rid       bigint;
begin
  -- 1. parse ESPN responses that have arrived (pg_net keeps responses ~6 h)
  for r in select f.request_id, f.et_date, h.status_code, h.content
           from ops.lines_fetches f join net._http_response h on h.id = f.request_id
           where f.parsed_utc is null loop
    if r.status_code = 200 then
      delete from ops.lines_schedule where et_date = r.et_date;
      insert into ops.lines_schedule (et_date, game_id, tip_utc, completed, refreshed_utc)
      select r.et_date, e->>'id', (e->>'date')::timestamptz,
             coalesce((e->'status'->'type'->>'completed')::boolean, false), p_now
      from jsonb_array_elements(coalesce(r.content::jsonb->'events', '[]'::jsonb)) e
      on conflict do nothing;
    end if;
    update ops.lines_fetches set status_code = r.status_code, parsed_utc = p_now where request_id = r.request_id;
  end loop;

  if et::time < time '06:30' or et::time > time '23:00' then
    return reasons;
  end if;

  -- 2. refresh the scoreboard at most every 30 min
  if not p_dry_run and not exists (select 1 from ops.lines_fetches where et_date = d and requested_utc > p_now - interval '30 minutes') then
    rid := net.http_get(url := 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard',
                        params := jsonb_build_object('dates', to_char(d, 'YYYYMMDD'), 'limit', '100'),
                        timeout_milliseconds := 10000);
    insert into ops.lines_fetches (request_id, et_date, requested_utc) values (rid, d, p_now);
  end if;

  if et::time < time '07:00' then
    return reasons;
  end if;

  -- 3. what is due
  known := exists (select 1 from ops.lines_fetches where et_date = d and status_code = 200);
  select count(*) into open_tips from ops.lines_schedule where et_date = d and tip_utc > p_now and not completed;
  if (mm between 7 and 11 or mm between 37 and 41) and (open_tips > 0 or not known) then
    reasons := reasons || format('slot %s', to_char(date_trunc('hour', et) + (case when mm >= 30 then 30 else 0 end) * interval '1 minute' + interval '7 minutes', 'HH24:MI'));
  end if;
  for r in select distinct tip_utc from ops.lines_schedule
           where et_date = d and not completed and tip_utc - p_now between interval '8 minutes' and interval '13 minutes' loop
    reasons := reasons || format('pretip %s', to_char(r.tip_utc at time zone 'America/New_York', 'HH24:MI'));
  end loop;

  -- 4. keep only reasons not dispatched yet today; one GitHub call covers them all
  select coalesce(array_agg(x), '{}') into reasons from unnest(reasons) x
  where not exists (select 1 from ops.lines_dispatches where et_date = d and reason = x);
  if cardinality(reasons) = 0 or p_dry_run then
    return reasons;
  end if;
  select decrypted_secret into pat from vault.decrypted_secrets where name = 'github_lines_pat';
  if pat is null then
    raise warning 'ops.lines_tick: Vault secret github_lines_pat missing; nothing dispatched';
    return '{}';
  end if;
  rid := net.http_post(
    url := 'https://api.github.com/repos/jbl2027/nba-prop-model/actions/workflows/lines.yml/dispatches',
    body := jsonb_build_object('ref', 'main', 'inputs', jsonb_build_object('task', 'collect')),
    headers := jsonb_build_object('Authorization', 'Bearer ' || pat, 'Accept', 'application/vnd.github+json',
                                  'X-GitHub-Api-Version', '2022-11-28', 'Content-Type', 'application/json',
                                  'User-Agent', 'nbaprops-lines-scheduler'),
    timeout_milliseconds := 10000);
  foreach why in array reasons loop
    insert into ops.lines_dispatches values (d, why, p_now, rid) on conflict do nothing;
  end loop;

  -- 5. housekeeping: 30 days of log
  delete from ops.lines_dispatches where et_date < d - 30;
  delete from ops.lines_fetches where et_date < d - 30;
  delete from ops.lines_schedule where et_date < d - 30;
  return reasons;
end;
$$;
revoke all on function ops.lines_tick(timestamptz, boolean) from public, anon, authenticated;

-- Dispatches with GitHub's answer (204 = run queued; 401 = token expired/revoked; null = no answer yet / timed out)
create or replace view ops.lines_dispatch_status as
select d.et_date, d.reason, d.dispatched_utc, d.dispatched_utc at time zone 'America/New_York' as dispatched_et,
       d.request_id, h.status_code, h.timed_out, h.error_msg
from ops.lines_dispatches d
left join net._http_response h on h.id = d.request_id;
revoke all on ops.lines_dispatch_status from public, anon, authenticated;

select cron.schedule('nbaprops-lines-dispatch', '2,7,12,17,22,27,32,37,42,47,52,57 * * * *', 'select ops.lines_tick()');
