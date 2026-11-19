-- 045: founding-member waitlist (user 2026-11-18, pricing report: paid plans ~January, founding price for the first 100).
-- Visitors (landing page, signed out) leave an email; signed-in users join with their account email in one click.
-- Table is private (RLS, no policies, no grants): only these two functions touch it. Service role reads it for the
-- launch email. Re-running is safe.

create table if not exists public.founding_waitlist (
  email      text primary key check (email = lower(email) and length(email) <= 254),
  user_id    uuid references auth.users (id) on delete set null,
  source     text not null default 'landing',
  created_at timestamptz not null default now()
);
alter table public.founding_waitlist enable row level security;
revoke all on public.founding_waitlist from anon, authenticated;

-- Join: signed in -> the account's email (p_email ignored); signed out -> p_email, validated. Returns 'joined' or
-- 'already' (never reveals anything else about the list).
create or replace function public.join_founding_waitlist(p_email text default null, p_source text default 'landing')
returns text
language plpgsql
security definer
set search_path = public
as $$
declare
  v_uid   uuid := auth.uid();
  v_email text;
  v_new   boolean;
begin
  if v_uid is not null then
    select lower(u.email) into v_email from auth.users u where u.id = v_uid;
  else
    v_email := lower(trim(coalesce(p_email, '')));
  end if;
  if v_email is null or length(v_email) > 254 or v_email !~ '^[^@\s]+@[^@\s]+\.[a-z]{2,}$' then
    raise exception 'invalid email' using errcode = '22023';
  end if;
  insert into founding_waitlist (email, user_id, source)
  values (v_email, v_uid, left(coalesce(nullif(trim(p_source), ''), 'landing'), 40))
  on conflict (email) do update set user_id = coalesce(founding_waitlist.user_id, excluded.user_id)
  returning (xmax = 0) into v_new;
  return case when v_new then 'joined' else 'already' end;
end $$;

-- Signed-in users: is my account email on the list? (Today page shows "You're on the list".)
create or replace function public.on_founding_waitlist()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from founding_waitlist w
    where w.user_id = auth.uid() or w.email = (select lower(u.email) from auth.users u where u.id = auth.uid())
  )
$$;

revoke all on function public.join_founding_waitlist(text, text) from public;
revoke all on function public.on_founding_waitlist() from public;
grant execute on function public.join_founding_waitlist(text, text) to anon, authenticated;
grant execute on function public.on_founding_waitlist() to authenticated;
