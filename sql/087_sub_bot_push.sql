-- sql/087: r/PropPredictor bot by PUSH (2026-12-22, user). Reddit refused the Devvit HTTP allowlist for both our
-- supabase.co host and theproppredictor.com (personal domains are never approved), so the app no longer fetches anything:
-- Supabase sends each due post to the app's external endpoint (Devvit "external endpoints", managed token), with its
-- graphics as data URLs (sub_posts.images, filled by nbaprops/content/subreddit.py), and reads the answer on the next tick.
--
-- Needs two Vault secrets (SQL editor; never print them):
--   select vault.create_secret('<devvit_at_... managed token>', 'devvit_app_token');
--   select vault.create_secret('https://proppredictorbot-<subreddit id>-external.devvit.net/external/post', 'devvit_bot_url');
-- Without them the tick does nothing (Reddit has to grant the external-endpoints access first).
-- The old pull path (sub_bot_queue / sub_bot_done, sql/082) stays: both claim posts the same way (queued -> posting).

alter table public.sub_posts add column if not exists images    jsonb;        -- {"<card url>": "data:image/png;base64,..."}
alter table public.sub_posts add column if not exists push_req  bigint;       -- pg_net request id of the last push
alter table public.sub_posts add column if not exists pushed_at timestamptz;

create or replace function ops.sub_bot_push_tick(p_now timestamptz default now())
returns text
language plpgsql
security definer
set search_path = public, ops, pg_catalog
as $$
declare
  v_token text;
  v_url   text;
  r       record;
  j       jsonb;
  ok      int := 0;
  bad     int := 0;
  sent    int := 0;
begin
  select decrypted_secret into v_token from vault.decrypted_secrets where name = 'devvit_app_token';
  select decrypted_secret into v_url   from vault.decrypted_secrets where name = 'devvit_bot_url';
  if v_token is null or v_url is null then
    return 'no devvit_app_token / devvit_bot_url in Vault';
  end if;

  -- 1. answers to earlier pushes (an answer that never comes counts as a failed try after 10 minutes)
  for r in select p.id, p.attempts, p.pushed_at, h.id as hid, h.status_code, h.content, h.timed_out, h.error_msg
             from sub_posts p left join net._http_response h on h.id = p.push_req
            where p.status = 'posting' and p.push_req is not null
              and (h.id is not null or p.pushed_at < p_now - interval '10 minutes') loop
    j := null;
    begin
      j := r.content::jsonb;
    exception when others then
      j := null;
    end;
    if r.status_code = 200 and j ->> 'reddit_id' is not null then
      update sub_posts set status = 'posted', reddit_id = j ->> 'reddit_id', reddit_url = j ->> 'url', error = null,
                           posted_at = p_now, updated_at = p_now, push_req = null, images = null
       where id = r.id;
      ok := ok + 1;
    else
      update sub_posts set status = case when attempts >= 3 then 'failed' else 'queued' end,
                           error = left(coalesce(j ->> 'error', r.error_msg,
                                                 case when r.hid is null then 'no answer within 10 minutes' end,
                                                 'HTTP ' || r.status_code || ': ' || left(r.content, 300)), 1000),
                           updated_at = p_now, push_req = null
       where id = r.id;
      bad := bad + 1;
    end if;
  end loop;

  -- 2. stale posts (more than 6 h late: a pick card after tip) are skipped, as in sub_bot_queue
  update sub_posts set status = 'skipped', error = 'stale: not posted within 6 h of post_at', updated_at = p_now
   where status = 'queued' and post_at < p_now - interval '6 hours';

  -- 3. push what is due, at most 2 per tick (the endpoint takes 5 requests a second; uploads take a few seconds)
  for r in select id, kind, title, flair, blocks, sticky, images from sub_posts
            where status = 'queued' and post_at <= p_now and attempts < 3
            order by post_at, id
            limit 2
            for update skip locked loop
    update sub_posts set status = 'posting', attempts = attempts + 1, updated_at = p_now, pushed_at = p_now,
                         push_req = net.http_post(
                           url := v_url,
                           body := jsonb_build_object('id', r.id, 'kind', r.kind, 'title', r.title, 'flair', r.flair,
                                                      'blocks', r.blocks, 'sticky', r.sticky,
                                                      'images', coalesce(r.images, '{}'::jsonb)),
                           headers := jsonb_build_object('Content-Type', 'application/json',
                                                         'Authorization', 'bearer ' || v_token),
                           timeout_milliseconds := 120000)
     where id = r.id;
    sent := sent + 1;
  end loop;
  return format('posted %s, failed %s, pushed %s', ok, bad, sent);
end;
$$;
revoke all on function ops.sub_bot_push_tick(timestamptz) from public, anon, authenticated;

select cron.unschedule('nbaprops-sub-bot-push') where exists (select 1 from cron.job where jobname = 'nbaprops-sub-bot-push');
select cron.schedule('nbaprops-sub-bot-push', '*/5 * * * *', 'select ops.sub_bot_push_tick()');

-- Check: select ops.sub_bot_push_tick();   -> 'no devvit_app_token / devvit_bot_url in Vault' until the secrets exist
--        select id, kind, status, attempts, error, reddit_url from sub_posts order by post_at desc limit 10;
