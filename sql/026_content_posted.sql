-- Content page "posted" checkboxes + results dispatch without a daily results card (2026-10-30). Run after 021-025.
-- Re-runnable.
--   1. content_posts.posted_at: when an admin ticked the post as posted (null = not yet). Set only through
--      content_mark_posted (admins), so the table keeps no write grants for signed-in users. The content job carries
--      it over when it rebuilds a slot (scripts/content.py store_posts).
--   2. ops.content_tick: the results task (grading, cheat sheet, cashed recaps, Monday weekly) no longer stores a
--      daily results post, so "no results posts yet" can't be its stop signal: dispatch once a day from 08:15 ET,
--      plus one retry before 11:00 if that run stored nothing (no sheet, no recaps), on days with games yesterday or today.

alter table public.content_posts add column if not exists posted_at timestamptz;

create or replace function public.content_mark_posted(p_post_date date, p_slot text, p_name text, p_platform text,
                                                      p_posted boolean)
returns timestamptz
language plpgsql
security definer
set search_path = public, pg_catalog
as $$
declare
  v_at timestamptz;
begin
  if not public.has_role(auth.uid(), 'admin') then
    raise exception 'admins only';
  end if;
  update public.content_posts set posted_at = case when p_posted then now() end
  where post_date = p_post_date and slot = p_slot and name = p_name and platform = p_platform
  returning posted_at into v_at;
  return v_at;
end;
$$;
revoke all on function public.content_mark_posted(date, text, text, text, boolean) from public, anon;
grant execute on function public.content_mark_posted(date, text, text, text, boolean) to authenticated;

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
