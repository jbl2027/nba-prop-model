-- Profiles (display name + how they found us) and "Last updated" times for Today / Edges.
-- Run once in the Supabase SQL editor after the frontend's supabase/auth-setup.sql (uses has_role). Re-runnable.
--
-- profiles: one row per account. Sign-up passes options.data = { display_name, referral_source, referral_other } to
-- supabase.auth.signUp; the trigger copies it here (cleaned: name trimmed to 40 chars, unknown sources -> null, so a bad
-- value never blocks a sign-up). Users read their own row and may change only display_name; admins read every row.
-- v_referral_counts: sign-ups per source (runs as the caller, so only admins see everyone).
-- v_last_updated: per ET game date, when projections were last made (early / morning / pre-tip run) and when lines were last
-- checked (a lines run that fetched PropLine) and edges recomputed. Signed-in users only.

-- ---------------------------------------------------------------- profiles
create table if not exists public.profiles (
  user_id         uuid primary key references auth.users(id) on delete cascade,
  display_name    text check (char_length(display_name) between 1 and 40),
  referral_source text check (referral_source in ('reddit', 'x', 'instagram', 'facebook', 'google', 'ai_search',
                                                  'friends_family', 'other')),
  referral_other  text check (char_length(referral_other) <= 100),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
alter table public.profiles enable row level security;
revoke all on public.profiles from anon, authenticated;
grant select on public.profiles to authenticated;
grant update (display_name) on public.profiles to authenticated;
grant all on public.profiles to service_role;

drop policy if exists "Users read own profile" on public.profiles;
create policy "Users read own profile" on public.profiles
  for select to authenticated using (user_id = auth.uid());
drop policy if exists "Admins read all profiles" on public.profiles;
create policy "Admins read all profiles" on public.profiles
  for select to authenticated using (public.has_role(auth.uid(), 'admin'));
drop policy if exists "Users update own profile" on public.profiles;
create policy "Users update own profile" on public.profiles
  for update to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());

create or replace function public.profile_from_meta(_id uuid, _meta jsonb)
returns void
language sql
security definer
set search_path = public
as $$
  insert into public.profiles (user_id, display_name, referral_source, referral_other)
  select _id,
         nullif(left(btrim(coalesce(_meta ->> 'display_name', '')), 40), ''),
         case when _meta ->> 'referral_source' in ('reddit', 'x', 'instagram', 'facebook', 'google', 'ai_search',
                                                   'friends_family', 'other') then _meta ->> 'referral_source' end,
         nullif(left(btrim(coalesce(_meta ->> 'referral_other', '')), 100), '')
  on conflict (user_id) do nothing
$$;
revoke execute on function public.profile_from_meta(uuid, jsonb) from public, anon, authenticated;

create or replace function public.handle_new_user_profile()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  perform public.profile_from_meta(new.id, coalesce(new.raw_user_meta_data, '{}'::jsonb));
  return new;
end;
$$;
revoke execute on function public.handle_new_user_profile() from public, anon, authenticated;

drop trigger if exists on_auth_user_created_profile on auth.users;
create trigger on_auth_user_created_profile
  after insert on auth.users
  for each row execute function public.handle_new_user_profile();

create or replace function public.touch_profile()
returns trigger
language plpgsql
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;
drop trigger if exists profiles_touch on public.profiles;
create trigger profiles_touch before update on public.profiles for each row execute function public.touch_profile();

-- existing accounts (no name / source yet unless their metadata has one)
select public.profile_from_meta(id, coalesce(raw_user_meta_data, '{}'::jsonb)) from auth.users;

drop view if exists public.v_referral_counts;
create view public.v_referral_counts with (security_invoker = true) as
select coalesce(referral_source, 'unknown') as referral_source, count(*) as signups,
       min(created_at) as first_signup, max(created_at) as last_signup
from public.profiles
group by 1;
revoke all on public.v_referral_counts from anon;
grant select on public.v_referral_counts to authenticated;

-- ---------------------------------------------------------------- last updated
drop view if exists public.v_last_updated;
create view public.v_last_updated as
with p as (
  select target_date as game_date, max(finished_utc) as projections_at,
         (array_agg(mode order by finished_utc desc))[1] as projections_version
  from pipeline_runs
  where run_kind = 'live' and mode in ('early', 'morning', 'pretip') and status in ('ok', 'partial') and finished_utc is not null
  group by target_date
),
l as (
  select et_date as game_date, max(finished_utc) as lines_checked_at
  from prop_runs
  where status = 'ok' and finished_utc is not null
  group by et_date
),
s as (
  select d as game_date, max(r.started_utc + r.ms * interval '1 millisecond') as edges_refreshed_at
  from store_refresh_runs r, unnest(r.dates) d
  group by d
)
select game_date, p.projections_at, case p.projections_version when 'pretip' then 'pre-tip' else p.projections_version end
         as projections_version,
       l.lines_checked_at, s.edges_refreshed_at
from p full join l using (game_date) full join s using (game_date);
revoke all on public.v_last_updated from anon;
grant select on public.v_last_updated to authenticated;
