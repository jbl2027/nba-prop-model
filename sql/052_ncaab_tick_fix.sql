-- 052: fix the NCAAB scheduler (2026-11-20). sql/048 created ops.ncaab_tick(timestamptz) for the model / paper log, but
-- sql/028's line collector is ops.ncaab_tick(timestamptz, boolean). Both cron jobs call `select ops.ncaab_tick()`, which
-- Postgres can't resolve ("function ops.ncaab_tick() is not unique"), so from 2026-11-19 ~2:20 PM ET NO college lines were
-- fetched, the model was never dispatched and nothing was paper-logged.
-- Second clash: 048's `create table if not exists ops.ncaab_dispatches` was a no-op (028 already has that table with
-- columns et_date, reason, request_id), so the model tick's 4-value insert would fail too.
-- Fix: the model / paper tick gets its own name, ops.ncaab_model_tick, and its own table ops.ncaab_model_dispatches; the
-- overload is dropped (028's line tick and its table are untouched). At the end: one line fetch right now (no waiting for
-- the next :12 slot). Re-runnable.

drop function if exists ops.ncaab_tick(timestamptz);

create table if not exists ops.ncaab_model_dispatches (et_date date not null, reason text not null,
  dispatched_utc timestamptz not null, request_id bigint, primary key (et_date, reason));
alter table ops.ncaab_model_dispatches enable row level security;
revoke all on ops.ncaab_model_dispatches from public, anon, authenticated;
-- 048's rows never made it in (insert failed), but drop any 'predict %' strays from the line tick's table
delete from ops.ncaab_dispatches where reason like 'predict %';

create or replace function ops.ncaab_model_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d date := et::date;
  t time := et::time;
  slot text := to_char(date_trunc('hour', et) + interval '30 min' * floor(extract(minute from et) / 30), 'HH24:MI');
  pat text; rid bigint; msg text := ''; m text;
begin
  if t between '08:00' and '09:45'
     and exists (select 1 from ncaab_games where game_date = d and status not in ('STATUS_POSTPONED', 'STATUS_CANCELED'))
     and not exists (select 1 from ncaab_predictions where game_date = d)
     and not exists (select 1 from ops.ncaab_model_dispatches where et_date = d and reason = 'predict ' || slot) then
    select decrypted_secret into pat from vault.decrypted_secrets where name = 'github_lines_pat';
    if pat is null then
      raise warning 'ops.ncaab_model_tick: Vault secret github_lines_pat missing';
    else
      rid := net.http_post(
        url := 'https://api.github.com/repos/jbl2027/nba-prop-model/actions/workflows/ncaab_model.yml/dispatches',
        body := jsonb_build_object('ref', 'main'),
        headers := jsonb_build_object('Authorization', 'Bearer ' || pat, 'Accept', 'application/vnd.github+json',
                                      'X-GitHub-Api-Version', '2022-11-28', 'Content-Type', 'application/json',
                                      'User-Agent', 'nbaprops-ncaab-scheduler'),
        timeout_milliseconds := 10000);
      insert into ops.ncaab_model_dispatches values (d, 'predict ' || slot, p_now, rid) on conflict do nothing;
      msg := msg || 'dispatched predict; ';
    end if;
  end if;
  if t between '10:05' and '13:00' and exists (select 1 from ncaab_predictions where game_date = d) then
    foreach m in array array['am', 'open'] loop
      if not exists (select 1 from ops.ncaab_paper_runs where run_date = d and mode = m) then
        msg := msg || format('%s logged %s for %s; ', m, ops.ncaab_paper_log(d, p_now, m), d);
      end if;
    end loop;
  end if;
  if t >= '03:00' and exists (select 1 from ncaab_paper_bets where game_date = d - 1 and closed_utc is null) then
    msg := msg || format('closed %s for %s', ops.ncaab_paper_close(d - 1), d - 1);
  end if;
  delete from ops.ncaab_model_dispatches where et_date < d - 30;
  return msg;
end;
$$;
revoke all on function ops.ncaab_model_tick(timestamptz) from public, anon, authenticated;

select cron.unschedule('nbaprops-ncaab-model') where exists (select 1 from cron.job where jobname = 'nbaprops-ncaab-model');
select cron.schedule('nbaprops-ncaab-model', '*/15 * * * *', 'select ops.ncaab_model_tick()');

-- Fetch college lines now (same request as 028's tick; parsed by the next 5-min tick). Counts toward the shared 700 cap.
do $$
declare key text; rid bigint; d date := (now() at time zone 'America/New_York')::date;
begin
  select decrypted_secret into key from vault.decrypted_secrets where name = 'propline_api_key';
  rid := net.http_get(
    url := 'https://api.prop-line.com/v1/sports/basketball_ncaab/odds',
    params := jsonb_build_object('markets', 'h2h,spreads,totals', 'bookmakers',
      'pinnacle,draftkings,fanduel,fanatics,betrivers,thescorebet,betonlineag,bovada,kalshi,polymarket'),
    headers := jsonb_build_object('X-API-Key', trim(key)),
    timeout_milliseconds := 60000);
  insert into ops.ncaab_fetches (request_id, reason, et_date, requested_utc) values (rid, 'manual 052', d, now());
  insert into prop_api_usage (usage_date, requests, cap, updated_utc) values ((now() at time zone 'UTC')::date, 1, 700, now())
  on conflict (usage_date) do update set requests = prop_api_usage.requests + 1, updated_utc = now();
end $$;

-- Check (no errors):
--   select ops.ncaab_tick(now(), true);      -- line collector, dry run
--   select ops.ncaab_model_tick(now());
--   select jobname, command from cron.job where jobname like 'nbaprops-ncaab%';
