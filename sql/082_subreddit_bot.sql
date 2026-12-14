-- r/PropPredictor bot (2026-12-14, user): a Reddit Developer Platform (Devvit) app installed on r/PropPredictor posts
-- what Python queues here (nbaprops/content/subreddit.py, content plan docs/SUBREDDIT_BOT.md).
-- The app holds SUBREDDIT_BOT_TOKEN (a Devvit secret setting; only its SHA-256 is in this file) and the public anon
-- key, and calls two functions through PostgREST:
--   sub_bot_queue(p_token)  -> claims the posts that are due (status queued -> posting) and returns them
--   sub_bot_done(p_token, p_id, p_reddit_id, p_url, p_error) -> posted / failed (failed retries up to 3 tries)
-- Nothing here touches the r/sportsbook posts (content_posts); the user keeps posting those by hand.

create table if not exists public.sub_posts (
  id          bigserial primary key,
  post_date   date not null,
  kind        text not null,                -- daily | cbb_part | rankings | pieces | roles | cbb_games | discussion
  title       text not null,
  flair       text,
  blocks      jsonb not null default '[]',  -- [{t:'h'|'p'|'img'|'list'|'table'|'hr', ...}] (docs/SUBREDDIT_BOT.md)
  sticky      boolean not null default false,
  post_at     timestamptz not null,
  status      text not null default 'queued'
              check (status in ('part', 'queued', 'posting', 'posted', 'failed', 'skipped')),
  attempts    int not null default 0,
  reddit_id   text,
  reddit_url  text,
  error       text,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  posted_at   timestamptz,
  unique (post_date, kind)
);

alter table public.sub_posts enable row level security;
revoke all on public.sub_posts from public, anon, authenticated;
grant all on public.sub_posts to service_role;
grant usage, select on sequence public.sub_posts_id_seq to service_role;
drop policy if exists "Admins read" on public.sub_posts;
create policy "Admins read" on public.sub_posts for select to authenticated using (public.has_role(auth.uid(), 'admin'));
grant select on public.sub_posts to authenticated;

create or replace function public.sub_bot_ok(p_token text)
returns boolean
language sql
stable
set search_path = public, extensions, pg_catalog
as $$
  select p_token is not null
     and encode(extensions.digest(p_token, 'sha256'), 'hex') = '2430a06eed0f9016ad4392c38fc741121f6b5d7ace629e7baaa269d984e28a05';
$$;
revoke all on function public.sub_bot_ok(text) from public, anon, authenticated;

create or replace function public.sub_bot_queue(p_token text)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_catalog
as $$
declare out jsonb;
begin
  if not public.sub_bot_ok(p_token) then
    raise exception 'invalid token';
  end if;
  -- a post that is more than 6 hours late is stale (a pick card after tip): skip it
  update sub_posts set status = 'skipped', error = 'stale: not posted within 6 h of post_at', updated_at = now()
   where status = 'queued' and post_at < now() - interval '6 hours';
  -- a claim the app never answered (crash / timeout) goes back to the queue after 20 minutes
  update sub_posts set status = 'queued', updated_at = now()
   where status = 'posting' and updated_at < now() - interval '20 minutes' and attempts < 3;
  with due as (
    select id from sub_posts
     where status = 'queued' and post_at <= now() and attempts < 3
     order by post_at, id
     limit 2                                  -- at most 2 posts per 15-minute tick
     for update skip locked
  ), claimed as (
    update sub_posts p set status = 'posting', attempts = p.attempts + 1, updated_at = now()
      from due where p.id = due.id
    returning p.id, p.kind, p.title, p.flair, p.blocks, p.sticky, p.post_at
  )
  select coalesce(jsonb_agg(jsonb_build_object('id', id, 'kind', kind, 'title', title, 'flair', flair,
                                               'blocks', blocks, 'sticky', sticky) order by post_at, id), '[]'::jsonb)
    into out from claimed;
  return out;
end;
$$;
revoke all on function public.sub_bot_queue(text) from public;
grant execute on function public.sub_bot_queue(text) to anon, service_role;

create or replace function public.sub_bot_done(p_token text, p_id bigint, p_reddit_id text default null,
                                               p_url text default null, p_error text default null)
returns text
language plpgsql
volatile
security definer
set search_path = public, pg_catalog
as $$
declare st text;
begin
  if not public.sub_bot_ok(p_token) then
    raise exception 'invalid token';
  end if;
  update sub_posts
     set status = case when p_reddit_id is not null then 'posted'
                       when attempts >= 3 then 'failed' else 'queued' end,
         reddit_id = coalesce(p_reddit_id, reddit_id),
         reddit_url = coalesce(p_url, reddit_url),
         error = left(p_error, 1000),
         posted_at = case when p_reddit_id is not null then now() else posted_at end,
         updated_at = now()
   where id = p_id and status = 'posting'
  returning status into st;
  return coalesce(st, 'not found');
end;
$$;
revoke all on function public.sub_bot_done(text, bigint, text, text, text) from public;
grant execute on function public.sub_bot_done(text, bigint, text, text, text) to anon, service_role;

-- Check (any token but the real one): select public.sub_bot_queue('x');  -> ERROR: invalid token
