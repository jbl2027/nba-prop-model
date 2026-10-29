-- Daily marketing content (scripts/content.py, .github/workflows/content.yml). Run in the Supabase SQL editor after
-- 019 (same Vault PAT `github_lines_pat`, Actions read/write on this repo). Re-runnable. Choose "run without RLS"
-- if asked about the ops objects (ops is private); the public tables below enable RLS themselves.
--
-- Morning flow (ET), dispatched by pg_cron (GitHub cron is often hours late):
--   08:15  results    grade yesterday's content picks, results card + captions, delete content older than 30 days (3 before 2026-10-29)
--   10:30  shortlist  flagged props with red flags (injury, minutes, teammate out, thin market, form) -> content_shortlists
--   10:40  agent      the Claude morning agent reads the shortlist (content_agent_shortlist), researches the news and
--                     submits a selection (content_agent_submit). Token in Vault `content_agent_token`; it never gets
--                     the service key.
--   10:50  picks      cards + captions from the agent's selection (rules-only fallback if none), picks recorded in
--                     content_picks before tip (never overwritten) so the posted record can't be cherry-picked.
-- Each step retries every 15 min until done (results until 11:00, shortlist/picks until 13:00). Picks wait for the
-- agent's selection until 11:15, then fall back to rules. Days without games (or without yesterday's games) skip.
-- Admins read everything (the site's Content page); anon / other users get nothing.
-- Check it:  select * from ops.content_dispatch_status order by dispatched_utc desc limit 20;  (HTTP 204 = dispatched)

-- ---------------------------------------------------------------- tables
create table if not exists public.content_shortlists (
  post_date   date primary key,
  created_at  timestamptz not null default now(),
  version     text,                                  -- projection version the shortlist used (early / morning)
  candidates  jsonb not null                         -- [{key, player_name, matchup, stat_label, side, line, ..., flags}]
);
create table if not exists public.content_selections (
  post_date   date primary key,
  created_at  timestamptz not null default now(),
  source      text not null default 'agent',
  selection   jsonb not null                         -- {potd, props[], parlay[], notes{key: why}}
);
create table if not exists public.content_picks (
  pick_date    date not null,
  kind         text not null check (kind in ('potd', 'prop', 'parlay')),
  player_key   text not null,
  player_name  text not null,
  game_id      text not null,
  tip_utc      timestamptz not null,
  market       text not null,
  side         text not null check (side in ('over', 'under')),
  line         numeric not null,
  price        numeric,
  book         text,
  projection   numeric,
  proj_version text,
  note         text,
  chosen_by    text not null,                        -- agent | rules
  recorded_at  timestamptz not null,
  result       text check (result in ('win', 'loss', 'push', 'void')),
  actual       numeric,
  units        numeric,
  graded_at    timestamptz,
  primary key (pick_date, kind, player_key, market)
);
create table if not exists public.content_posts (
  post_date   date not null,
  slot        text not null check (slot in ('picks', 'results')),
  name        text not null,                         -- potd | props | props_thread_N | parlay | results
  platform    text not null check (platform in ('reddit', 'x', 'instagram')),
  title       text,
  body        text not null,
  image_path  text,                                  -- object path in Storage bucket `content` (signed URL to show it)
  sort        int not null default 0,
  created_at  timestamptz not null default now(),
  primary key (post_date, slot, name, platform)
);

do $$
declare t text;
begin
  foreach t in array array['content_shortlists', 'content_selections', 'content_picks', 'content_posts'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from public, anon, authenticated', t);
    execute format('grant select on public.%I to authenticated', t);
    execute format('grant all on public.%I to service_role', t);
    execute format('drop policy if exists "Admins read" on public.%I', t);
    execute format('create policy "Admins read" on public.%I for select to authenticated '
                   'using (public.has_role(auth.uid(), ''admin''))', t);
  end loop;
end $$;

-- ---------------------------------------------------------------- images: private bucket, admins read
insert into storage.buckets (id, name, public)
values ('content', 'content', false)
on conflict (id) do update set public = false;

drop policy if exists "Admins read content images" on storage.objects;
create policy "Admins read content images" on storage.objects for select to authenticated
  using (bucket_id = 'content' and public.has_role(auth.uid(), 'admin'));

-- ---------------------------------------------------------------- morning agent (token, no service key)
-- Token: select vault.create_secret(encode(extensions.gen_random_bytes(24), 'hex'), 'content_agent_token');
-- then copy it from Vault (Project Settings > Vault) into the agent's environment. Never paste it in chat or the repo.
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
  select jsonb_build_object('post_date', post_date, 'version', version, 'created_at', created_at, 'candidates', candidates)
  into s from content_shortlists where post_date = p_date;
  return s;                                          -- null: shortlist not built yet (retry later)
end;
$$;

create or replace function public.content_agent_submit(p_token text, p_date date, p_selection jsonb)
returns text
language plpgsql
security definer
set search_path = public, pg_catalog
as $$
declare
  ok   boolean;
  keys text[];
  bad  text[];
begin
  select p_token is not null and p_token = decrypted_secret into ok
  from vault.decrypted_secrets where name = 'content_agent_token';
  if not coalesce(ok, false) then
    raise exception 'invalid token';
  end if;
  if exists (select 1 from content_picks where pick_date = p_date) then
    return 'picks already recorded for ' || p_date;
  end if;
  select array_agg(distinct k) into keys from (
    select p_selection ->> 'potd' as k
    union all select jsonb_array_elements_text(coalesce(p_selection -> 'props', '[]'))
    union all select jsonb_array_elements_text(coalesce(p_selection -> 'parlay', '[]'))
  ) x where k is not null;
  select array_agg(k) into bad from unnest(coalesce(keys, '{}')) k
  where not exists (select 1 from content_shortlists s, jsonb_array_elements(s.candidates) c
                    where s.post_date = p_date and c ->> 'key' = k);
  if bad is not null then
    raise exception 'keys not in the % shortlist: %', p_date, bad;
  end if;
  insert into content_selections (post_date, selection, source, created_at)
  values (p_date, p_selection, 'agent', now())
  on conflict (post_date) do update set selection = excluded.selection, source = 'agent', created_at = now();
  return 'ok';
end;
$$;

revoke all on function public.content_agent_shortlist(text, date) from public;
revoke all on function public.content_agent_submit(text, date, jsonb) from public;
grant execute on function public.content_agent_shortlist(text, date) to anon, authenticated, service_role;
grant execute on function public.content_agent_submit(text, date, jsonb) to anon, authenticated, service_role;

-- ---------------------------------------------------------------- dispatch content.yml
create table if not exists ops.content_dispatches (
  et_date        date not null,
  reason         text not null,                      -- 'results 08:15' | 'shortlist 10:30' | 'picks 10:45'
  dispatched_utc timestamptz not null,
  request_id     bigint,
  primary key (et_date, reason)
);
revoke all on ops.content_dispatches from public, anon, authenticated;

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
     and not exists (select 1 from public.content_posts where post_date = d and slot = 'results')
     and exists (select 1 from public.games where game_date = d - 1) then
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

create or replace view ops.content_dispatch_status as
select d.et_date, d.reason, d.dispatched_utc, d.dispatched_utc at time zone 'America/New_York' as dispatched_et,
       d.request_id, h.status_code, h.timed_out, h.error_msg
from ops.content_dispatches d
left join net._http_response h on h.id = d.request_id;
revoke all on ops.content_dispatch_status from public, anon, authenticated;

select cron.schedule('nbaprops-content-dispatch', '0,15,30,45 * * * *', 'select ops.content_tick()');
