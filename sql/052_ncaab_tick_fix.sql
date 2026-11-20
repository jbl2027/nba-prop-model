-- 052: fix the NCAAB scheduler (2026-11-20). sql/048 created ops.ncaab_tick(timestamptz) for the model / paper log, but
-- sql/028's line collector is ops.ncaab_tick(timestamptz, boolean). Both cron jobs call `select ops.ncaab_tick()`, which
-- Postgres can't resolve ("function ops.ncaab_tick() is not unique"), so from 2026-11-19 ~2:20 PM ET NO college lines were
-- fetched, the model was never dispatched and nothing was paper-logged.
-- Fix: the model / paper tick gets its own name, ops.ncaab_model_tick; the overload is dropped (028's line tick is untouched).
-- Re-runnable.

drop function if exists ops.ncaab_tick(timestamptz);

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
     and not exists (select 1 from ops.ncaab_dispatches where et_date = d and reason = 'predict ' || slot) then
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
      insert into ops.ncaab_dispatches values (d, 'predict ' || slot, p_now, rid) on conflict do nothing;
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
  delete from ops.ncaab_dispatches where et_date < d - 30;
  return msg;
end;
$$;
revoke all on function ops.ncaab_model_tick(timestamptz) from public, anon, authenticated;

select cron.unschedule('nbaprops-ncaab-model') where exists (select 1 from cron.job where jobname = 'nbaprops-ncaab-model');
select cron.schedule('nbaprops-ncaab-model', '*/15 * * * *', 'select ops.ncaab_model_tick()');

-- Check (both should return text, no error):
--   select ops.ncaab_tick(now(), true);      -- line collector, dry run
--   select ops.ncaab_model_tick(now());
--   select jobname, command from cron.job where jobname like 'nbaprops-ncaab%';
