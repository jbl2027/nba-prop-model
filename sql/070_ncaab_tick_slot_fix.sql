-- 070: fix for 065's ops.ncaab_model_tick (2026-11-28): content_posts.slot clashed with the plpgsql variable `slot`
-- (42702 ambiguous), so every tick from 21:30 ET failed: no night paper log, no night college post. Same function as 065
-- with the column qualified (065 is patched too). Re-runnable.
create or replace function ops.ncaab_model_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d date := et::date;
  tm date := et::date + 1;
  t time := et::time;
  slot text := to_char(date_trunc('hour', et) + interval '30 min' * floor(extract(minute from et) / 30), 'HH24:MI');
  am_from timestamptz := (d + time '03:00') at time zone 'America/New_York';
  night_from timestamptz := (d + time '20:00') at time zone 'America/New_York';
  night_ready boolean;
  msg text := ''; m text;
begin
  -- morning predictions for today (re-run after last night's run, which missed the late games)
  if t between '08:00' and '09:45'
     and exists (select 1 from ncaab_games where game_date = d and status not in ('STATUS_POSTPONED', 'STATUS_CANCELED'))
     and not exists (select 1 from ncaab_predictions where game_date = d and created_utc >= am_from)
     and not exists (select 1 from ops.ncaab_model_dispatches where et_date = d and reason = 'predict ' || slot) then
    insert into ops.ncaab_model_dispatches values (d, 'predict ' || slot, p_now, ops.ncaab_dispatch('ncaab_model.yml', null))
    on conflict do nothing;
    msg := msg || 'dispatched predict; ';
  end if;
  if t between '10:05' and '13:00' and exists (select 1 from ncaab_predictions where game_date = d) then
    foreach m in array array['am', 'open'] loop
      if not exists (select 1 from ops.ncaab_paper_runs where run_date = d and mode = m) then
        msg := msg || format('%s logged %s for %s; ', m, ops.ncaab_paper_log(d, p_now, m), d);
      end if;
    end loop;
    if d >= date '2026-12-01' and not exists (select 1 from ops.ncaab_paper_runs where run_date = d and mode = 'luck') then
      msg := msg || format('luck logged %s for %s; ', ops.ncaab_luck_log(d, p_now), d);
    end if;
  end if;
  -- night before: tomorrow's model (~21:00), then the night paper log + the college post (~21:30)
  if t between '21:00' and '23:30'
     and exists (select 1 from ncaab_games where game_date = tm and status not in ('STATUS_POSTPONED', 'STATUS_CANCELED')) then
    night_ready := exists (select 1 from ncaab_predictions where game_date = tm and created_utc >= night_from);
    if not night_ready and t <= '22:45'
       and not exists (select 1 from ops.ncaab_model_dispatches where et_date = d and reason = 'night ' || slot) then
      insert into ops.ncaab_model_dispatches values (d, 'night ' || slot, p_now,
        ops.ncaab_dispatch('ncaab_model.yml', jsonb_build_object('date', tm::text, 'daily', 'true')))
      on conflict do nothing;
      msg := msg || format('dispatched night predict for %s; ', tm);
    end if;
    if night_ready and t >= '21:30' then
      if not exists (select 1 from ops.ncaab_paper_runs where run_date = tm and mode = 'night') then
        msg := msg || format('night logged %s for %s; ', ops.ncaab_paper_log(tm, p_now, 'night'), tm);
      end if;
      if not exists (select 1 from ops.ncaab_model_dispatches where et_date = d and reason = 'content night')
         and not exists (select 1 from content_posts cp where cp.post_date = tm and cp.slot = 'ncaab') then
        insert into ops.ncaab_model_dispatches values (d, 'content night', p_now,
          ops.ncaab_dispatch('content.yml', jsonb_build_object('task', 'ncaab-night', 'date', tm::text)))
        on conflict do nothing;
        msg := msg || format('dispatched night college post for %s; ', tm);
      end if;
    end if;
  end if;
  if t >= '03:00' and exists (select 1 from ncaab_paper_bets where game_date = d - 1 and closed_utc is null) then
    msg := msg || format('closed %s for %s', ops.ncaab_paper_close(d - 1), d - 1);
  end if;
  delete from ops.ncaab_model_dispatches where et_date < d - 30;
  return msg;
end;
$$;
revoke all on function ops.ncaab_model_tick(timestamptz) from public, anon, authenticated;
