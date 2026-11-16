-- 040: ops.content_tick dispatches the X Studio -> Buffer task as soon as the day's picks are recorded (next 15-min
-- tick) instead of waiting 40 min after the last shortlist dispatch (2026-11-16: the 10:00 content run sat queued at
-- GitHub, the 10:15 tick dispatched a second shortlist, and the Studio post that came in at 10:21 waited until 11:00).
-- Everything else is sql/039's function unchanged. Safe to re-run.

create or replace function ops.content_tick(p_now timestamptz default now(), p_dry_run boolean default false)
returns text[]
language plpgsql
set search_path = ops, pg_catalog
as $$
declare
  et      timestamp := p_now at time zone 'America/New_York';
  d       date := et::date;
  t       time := et::time;
  qslot   text := to_char(date_trunc('hour', et) + floor(extract(minute from et) / 15) * interval '15 min', 'HH24:MI');
  tasks   text[] := '{}';
  task    text;
  why     text;
  pat     text;
  rid     bigint;
  fired   text[] := '{}';
  n_res   int;
  last_res timestamptz;
begin
  select count(*), max(dispatched_utc) into n_res, last_res
  from ops.content_dispatches where et_date = d and reason like 'results %';
  if t between '08:15' and '11:00'
     and exists (select 1 from public.games where game_date in (d - 1, d))
     and (n_res = 0
          or (n_res = 1 and p_now - last_res > interval '45 minutes'
              and not exists (select 1 from public.content_posts where post_date = d and slot in ('results', 'sheet')))) then
    tasks := tasks || 'results'::text;
  end if;
  -- shortlist from 10:00 once the morning run is ok (it lands ~9:51), else from 10:30 as before (2026-11-11, user)
  if not exists (select 1 from public.content_shortlists where post_date = d)
     and (t between '10:30' and '13:00'
          or (t between '10:00' and '10:30'
              and exists (select 1 from public.pipeline_runs where target_date = d and mode = 'morning'
                            and run_kind = 'live' and status = 'ok'))) then
    tasks := tasks || 'shortlist'::text;
  elsif t between '10:15' and '13:00' and not exists (select 1 from public.content_picks where pick_date = d)
        and exists (select 1 from public.content_shortlists where post_date = d and jsonb_array_length(candidates) > 0) then
    tasks := tasks || 'picks'::text;
  end if;
  -- X Studio posts waiting for Buffer (sql/039): render their cards + push; the picks run pushes them too if they
  -- are in by then, so this only fires for late ones. At most 3 a day, 40+ min apart, after the picks run.
  if t between '10:20' and '19:00'
     and exists (select 1 from public.content_posts where post_date = d and slot = 'studio' and platform = 'x'
                   and buffer_id is null and posted_at is null)
     -- wait for the picks run (it pushes them itself) instead of 40 min after a shortlist dispatch: on 2026-11-16 a
     -- queued run caused a second shortlist dispatch and held the Studio post until 11:00 (sql/040)
     and (exists (select 1 from public.content_picks where pick_date = d) or t >= '12:00')
     and (select count(*) from ops.content_dispatches where et_date = d and reason like 'buffer %') < 3
     and not exists (select 1 from ops.content_dispatches where et_date = d and reason like 'buffer %'
                       and p_now - dispatched_utc < interval '40 minutes') then
    tasks := tasks || 'buffer'::text;
  end if;
  foreach task in array tasks loop
    why := task || ' ' || qslot;
    continue when exists (select 1 from ops.content_dispatches where et_date = d and reason = why);
    fired := fired || why;
    continue when p_dry_run;
    if pat is null then
      select decrypted_secret into pat from vault.decrypted_secrets where name = 'github_lines_pat';
      if pat is null then
        raise warning 'ops.content_tick: Vault secret github_lines_pat missing; nothing dispatched';
        return fired;
      end if;
    end if;
    rid := net.http_post(
      url := 'https://api.github.com/repos/jbl2027/nba-prop-model/actions/workflows/content.yml/dispatches',
      body := jsonb_build_object('ref', 'main', 'inputs', jsonb_build_object('task', task)),
      headers := jsonb_build_object('Authorization', 'Bearer ' || pat, 'Accept', 'application/vnd.github+json',
                                    'X-GitHub-Api-Version', '2022-11-28', 'Content-Type', 'application/json',
                                    'User-Agent', 'nbaprops-content-scheduler'),
      timeout_milliseconds := 10000);
    insert into ops.content_dispatches values (d, why, p_now, rid) on conflict do nothing;
  end loop;
  delete from ops.content_dispatches where et_date < d - 30;
  return fired;
end;
$$;
revoke all on function ops.content_tick(timestamptz, boolean) from public, anon, authenticated;
