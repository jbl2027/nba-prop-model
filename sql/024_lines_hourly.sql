-- Lines collection hourly (2026-10-28, user: cut GitHub Actions minutes). The Supabase scheduler dispatches lines.yml at
-- :07 only (was :07 and :37), plus the 8-13 min pre-tip snapshots (closing lines / CLV) as before. Each run bills
-- at least 1 Actions minute: ~36 -> ~22 runs a day. Everything else is unchanged from sql/011. Re-runnable.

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
  if mm between 7 and 11 and (open_tips > 0 or not known) then
    reasons := reasons || format('slot %s', to_char(date_trunc('hour', et) + interval '7 minutes', 'HH24:MI'));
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
