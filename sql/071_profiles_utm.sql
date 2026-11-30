-- 071: UTM tags on sign-ups (2026-11-29, user). The site keeps the first tagged visit (utm_source / utm_medium /
-- utm_campaign + landing path, 30 days, frontend src/lib/utm.ts) and sends it in signUp options.data next to the
-- self-reported referral_source; the profile trigger now copies it to profiles. Only links from OUTSIDE the site are
-- tagged (Kit emails, social bios, the r/PropPredictor sidebar), never links between our own pages.
-- v_utm_counts: sign-ups per tag (security_invoker: admins see everyone, like v_referral_counts).
-- Re-runnable. Needs 018.

alter table public.profiles add column if not exists utm_source   text check (char_length(utm_source) <= 60);
alter table public.profiles add column if not exists utm_medium   text check (char_length(utm_medium) <= 60);
alter table public.profiles add column if not exists utm_campaign text check (char_length(utm_campaign) <= 80);
alter table public.profiles add column if not exists utm_landing  text check (char_length(utm_landing) <= 120);

create or replace function public.profile_from_meta(_id uuid, _meta jsonb)
returns void
language sql
security definer
set search_path = public
as $$
  insert into public.profiles (user_id, display_name, referral_source, referral_other,
                               utm_source, utm_medium, utm_campaign, utm_landing)
  select _id,
         nullif(left(btrim(coalesce(_meta ->> 'display_name', '')), 40), ''),
         case when _meta ->> 'referral_source' in ('reddit', 'x', 'instagram', 'facebook', 'google', 'ai_search',
                                                   'friends_family', 'other') then _meta ->> 'referral_source' end,
         nullif(left(btrim(coalesce(_meta ->> 'referral_other', '')), 100), ''),
         nullif(left(lower(regexp_replace(coalesce(_meta ->> 'utm_source', ''), '[^A-Za-z0-9_.-]', '', 'g')), 60), ''),
         nullif(left(lower(regexp_replace(coalesce(_meta ->> 'utm_medium', ''), '[^A-Za-z0-9_.-]', '', 'g')), 60), ''),
         nullif(left(lower(regexp_replace(coalesce(_meta ->> 'utm_campaign', ''), '[^A-Za-z0-9_.-]', '', 'g')), 80), ''),
         nullif(left(btrim(coalesce(_meta ->> 'utm_landing', '')), 120), '')
  on conflict (user_id) do nothing
$$;
revoke execute on function public.profile_from_meta(uuid, jsonb) from public, anon, authenticated;

-- sign-ups that came in after the site shipped but before this ran: copy their tags from the auth metadata
update public.profiles p
set utm_source   = nullif(left(lower(regexp_replace(coalesce(u.raw_user_meta_data ->> 'utm_source', ''), '[^A-Za-z0-9_.-]', '', 'g')), 60), ''),
    utm_medium   = nullif(left(lower(regexp_replace(coalesce(u.raw_user_meta_data ->> 'utm_medium', ''), '[^A-Za-z0-9_.-]', '', 'g')), 60), ''),
    utm_campaign = nullif(left(lower(regexp_replace(coalesce(u.raw_user_meta_data ->> 'utm_campaign', ''), '[^A-Za-z0-9_.-]', '', 'g')), 80), ''),
    utm_landing  = nullif(left(btrim(coalesce(u.raw_user_meta_data ->> 'utm_landing', '')), 120), '')
from auth.users u
where u.id = p.user_id and p.utm_source is null and u.raw_user_meta_data ? 'utm_source';

drop view if exists public.v_utm_counts;
create view public.v_utm_counts with (security_invoker = true) as
select coalesce(utm_source, '(none)') as utm_source, coalesce(utm_medium, '') as utm_medium,
       coalesce(utm_campaign, '') as utm_campaign, count(*) as signups,
       min(created_at) as first_signup, max(created_at) as last_signup
from public.profiles
group by 1, 2, 3;
revoke all on public.v_utm_counts from anon;
grant select on public.v_utm_counts to authenticated;

-- Check (this week, tag vs what they told us):
-- select coalesce(utm_source, '(none)') as tag, referral_source, count(*) from profiles
-- where created_at >= now() - interval '7 days' group by 1, 2 order by 3 desc;
