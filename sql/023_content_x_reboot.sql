-- X content reboot (2026-10-28): suggested posting time on every content post, a `sheet` slot (morning model cheat
-- sheet, built by the results job), and a results dispatch on days with games today but none yesterday (sheet only,
-- one attempt). Run after 021 / 022. Re-runnable.

alter table public.content_posts add column if not exists post_at text;     -- suggested ET time, e.g. '11:45 AM'
alter table public.content_posts drop constraint if exists content_posts_slot_check;
alter table public.content_posts add constraint content_posts_slot_check check (slot in ('picks', 'results', 'sheet'));
comment on column public.content_posts.name is
  'potd | props | parlay | x_potd | x_prop_N | x_question | results | weekly | cashed_N | sheet (props_thread_N before 2026-10-29)';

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
begin
  if t between '08:15' and '11:00'
     and ((not exists (select 1 from public.content_posts where post_date = d and slot = 'results')
           and exists (select 1 from public.games where game_date = d - 1))
          -- no games yesterday: one results run for the cheat sheet alone
          or (not exists (select 1 from public.content_posts where post_date = d and slot = 'sheet')
              and exists (select 1 from public.games where game_date = d)
              and not exists (select 1 from ops.content_dispatches where et_date = d and reason like 'results %'))) then
    tasks := tasks || 'results'::text;
  end if;
  if t between '10:30' and '13:00' and not exists (select 1 from public.content_shortlists where post_date = d) then
    tasks := tasks || 'shortlist'::text;
  elsif t between '10:45' and '13:00' and not exists (select 1 from public.content_picks where pick_date = d)
        and exists (select 1 from public.content_shortlists where post_date = d and jsonb_array_length(candidates) > 0) then
    tasks := tasks || 'picks'::text;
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
