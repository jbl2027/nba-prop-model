-- 039: X posts -> Buffer (2026-11-15, user). Every stored X post becomes a Buffer DRAFT (nbaprops/content/buffer.py,
-- AUTO = False) with its caption, its card (public image URL) and its suggested time; the user reviews and schedules in
-- Buffer. Reddit is unchanged.
--   * content_posts: Buffer columns (dedupe = buffer_id; status / tweet link / error synced back), image_url (public
--     copy of the card), card (X Studio graphic spec).
--   * Storage bucket `content-x` (public, PNG only): Buffer has no upload API and fetches the image at publish time.
--     File names are random; only X cards go there (they are public on X anyway). Deleted with the posts after 30 days.
--   * content_agent_submit_xposts (sql/034) accepts an optional `card` per post; a changed card drops the old image so
--     the next run renders it again.
--   * ops.content_tick (sql/035) also dispatches content.yml task `buffer` once X Studio posts are waiting (renders
--     their cards, pushes to Buffer): at most 3 a day, 40+ min apart.
-- Re-runnable.

alter table public.content_posts
  add column if not exists image_url        text,
  add column if not exists card             jsonb,
  add column if not exists buffer_id        text,
  add column if not exists buffer_status    text,          -- draft | scheduled | sending | sent | error | deleted
  add column if not exists buffer_error     text,
  add column if not exists buffer_link      text,          -- the tweet, once sent
  add column if not exists buffer_body      text,          -- text as last sent to Buffer (edit when it changes)
  add column if not exists buffer_due       timestamptz,
  add column if not exists buffer_synced_at timestamptz;

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('content-x', 'content-x', true, 5242880, array['image/png'])
on conflict (id) do update set public = true, allowed_mime_types = array['image/png'];

create or replace function public.content_agent_submit_xposts(p_token text, p_date date, p_posts jsonb)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_catalog
as $$
declare
  e   jsonb;
  c   jsonb;
  t   text;
  i   int := 0;
  n   int := 0;
  out jsonb := '[]';
  err text;
begin
  if not public.content_agent_ok(p_token) then
    raise exception 'invalid token';
  end if;
  if jsonb_array_length(coalesce(p_posts, '[]')) > 4 then
    raise exception 'at most 4 posts a day';
  end if;
  for e in select * from jsonb_array_elements(coalesce(p_posts, '[]'::jsonb)) loop
    i := i + 1;
    t := btrim(coalesce(e ->> 'text', ''));
    c := case when jsonb_typeof(e -> 'card') = 'object' then e -> 'card' end;
    err := null;
    if t = '' then err := 'empty text';
    elsif char_length(t) > 280 then err := format('over 280 characters (%s)', char_length(t));
    elsif t ~* '(https?://|www\.|\.com\M)' then err := 'no links in the post: put "link in reply" in media';
    elsif t ~* '\m(lock|locks|guarantee[ds]?|can''?t lose|free money|sure thing|max bet)\M' then err := 'banned hype word';
    elsif t ~ '\*\*' then err := 'no ** bold (use Unicode bold if needed)';
    elsif coalesce(e ->> 'post_at', '') !~ '^\d{2}:\d{2}$' then err := 'post_at must be HH:MI (ET)';
    elsif c is not null and coalesce(c ->> 'type', '') not in ('stats', 'list') then err := 'card.type must be stats or list';
    elsif c is not null and char_length(btrim(coalesce(c ->> 'title', ''))) not between 1 and 70 then
      err := 'card.title: 1-70 characters';
    elsif c is not null and c ->> 'type' = 'stats' and (jsonb_typeof(c -> 'stats') <> 'array'
          or jsonb_array_length(c -> 'stats') not between 1 and 4
          or exists (select 1 from jsonb_array_elements(c -> 'stats') s
                     where char_length(coalesce(s ->> 'value', '')) not between 1 and 14
                        or char_length(coalesce(s ->> 'label', '')) not between 1 and 28)) then
      err := 'card.stats: 1-4 items {value <= 14, label <= 28 chars}';
    elsif c is not null and c ->> 'type' = 'list' and (jsonb_typeof(c -> 'rows') <> 'array'
          or jsonb_array_length(c -> 'rows') not between 1 and 10
          or exists (select 1 from jsonb_array_elements(c -> 'rows') s
                     where char_length(coalesce(s ->> 'name', '')) not between 1 and 30
                        or char_length(coalesce(s ->> 'value', '')) not between 1 and 12
                        or char_length(coalesce(s ->> 'team', '')) > 4)) then
      err := 'card.rows: 1-10 items {name <= 30, value <= 12, team <= 4 chars}';
    elsif c is not null and char_length(coalesce(c ->> 'note', '')) > 90 then err := 'card.note: <= 90 characters';
    end if;
    if err is not null then
      out := out || jsonb_build_object('i', i, 'ok', false, 'error', err);
      continue;
    end if;
    n := n + 1;
    insert into content_posts (post_date, slot, name, platform, title, body, sort, post_at, card, created_at)
    values (p_date, 'studio', 'x_studio_' || n, 'x', nullif(btrim(coalesce(e ->> 'media', '')), ''), t, n,
            e ->> 'post_at', c, now())
    on conflict (post_date, slot, name, platform) do update
      set title = excluded.title, body = excluded.body, sort = excluded.sort, post_at = excluded.post_at,
          card = excluded.card,
          image_path = case when content_posts.card is distinct from excluded.card then null else content_posts.image_path end,
          image_url = case when content_posts.card is distinct from excluded.card then null else content_posts.image_url end,
          buffer_body = case when content_posts.card is distinct from excluded.card then null else content_posts.buffer_body end,
          created_at = now();                       -- posted_at and buffer_id kept
    out := out || jsonb_build_object('i', i, 'ok', true, 'name', 'x_studio_' || n);
  end loop;
  -- a resubmission with fewer posts drops the leftovers (never ones already posted or already in Buffer)
  delete from content_posts where post_date = p_date and slot = 'studio' and posted_at is null and buffer_id is null
    and coalesce(nullif(regexp_replace(name, '\D', '', 'g'), ''), '0')::int > n;
  return out;
end;
$$;
revoke all on function public.content_agent_submit_xposts(text, date, jsonb) from public;
grant execute on function public.content_agent_submit_xposts(text, date, jsonb) to anon, authenticated, service_role;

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
  -- are in by then, so this only fires for late ones. At most 3 a day, 40+ min apart.
  if t between '10:20' and '19:00'
     and exists (select 1 from public.content_posts where post_date = d and slot = 'studio' and platform = 'x'
                   and buffer_id is null and posted_at is null)
     and not exists (select 1 from ops.content_dispatches where et_date = d and reason like 'shortlist %'
                       and p_now - dispatched_utc < interval '40 minutes')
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
