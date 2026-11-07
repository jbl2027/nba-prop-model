-- 030: the reply agent must never answer our own posts (2026-11-07: it replied to our r/sportsbook props comment).
-- Recreates content_agent_submit_replies (sql/029) with a check on target_author / target_url against our accounts:
-- X @PropPredictorAI, Reddit u/No-pressure-1044. Re-runnable; grants are unchanged by create or replace.

create or replace function public.content_agent_submit_replies(p_token text, p_date date, p_replies jsonb)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_catalog
as $$
declare
  e      jsonb;
  v      jsonb;
  c      text;
  url    text;
  plat   text;
  n_have int;
  i      int := 0;
  out    jsonb := '[]';
  err    text;
  own_accounts text[] := array['proppredictorai', 'no-pressure-1044'];   -- our X / Reddit accounts (lower case)
begin
  if not public.content_agent_ok(p_token) then
    raise exception 'invalid token';
  end if;
  for e in select * from jsonb_array_elements(coalesce(p_replies, '[]'::jsonb)) loop
    i := i + 1;
    plat := e ->> 'platform';
    c := btrim(coalesce(e ->> 'comment', ''));
    url := btrim(coalesce(e ->> 'target_url', ''));
    err := null;
    if plat not in ('x', 'reddit') then err := 'platform must be x or reddit';
    elsif url !~ '^https://' then err := 'target_url must be the post / comment link';
    elsif c = '' then err := 'empty comment';
    elsif plat = 'x' and char_length(c) > 280 then err := 'X reply over 280 characters';
    elsif c ~* '(https?://|www\.|\.com\M)' then err := 'no links in replies';
    elsif c ~* '\m(lock|locks|guarantee[ds]?|can''?t lose|free money|sure thing|hammer)\M' then err := 'banned hype word';
    elsif c ~ '\*\*' then err := 'no ** bold';
    elsif lower(regexp_replace(coalesce(e ->> 'target_author', ''), '^(@|/?u/)', '')) = any (own_accounts)
          or exists (select 1 from unnest(own_accounts) a where lower(url) like '%/' || a || '/%'
                                                             or lower(url) like '%/user/' || a || '%') then
      err := 'that post is ours (PropPredictor account): never reply to ourselves';
    end if;
    if err is null then
      v := public.content_reply_verdict(p_date, e ->> 'player_key', e ->> 'market', e ->> 'side', (e ->> 'line')::numeric);
      if not (v ->> 'agrees')::boolean then err := 'model does not agree: ' || coalesce(v ->> 'reason', ''); end if;
    end if;
    if err is null then
      select count(*) into n_have from content_replies r
      where r.reply_date = p_date and r.platform = plat
        and (r.target_url, r.player_key, r.market) is distinct from (url, e ->> 'player_key', e ->> 'market');
      if n_have >= 4 then err := 'already 4 ' || plat || ' replies today'; end if;
    end if;
    if err is not null then
      out := out || jsonb_build_object('i', i, 'ok', false, 'error', err);
      continue;
    end if;
    insert into content_replies (reply_date, platform, target_url, target_author, target_excerpt, player_key, player_name,
                                 market, side, line, projection, margin, hits_last10, n_last10, comment, sort, created_at)
    values (p_date, plat, url, left(e ->> 'target_author', 100), left(e ->> 'target_excerpt', 280), e ->> 'player_key',
            v ->> 'player_name', e ->> 'market', e ->> 'side', (e ->> 'line')::numeric, (v ->> 'projection')::numeric,
            (v ->> 'margin')::numeric, (v ->> 'hits_last10')::int, (v ->> 'n_last10')::int, c,
            coalesce((e ->> 'sort')::int, i), now())
    on conflict (reply_date, platform, target_url, player_key, market) do update
      set target_author = excluded.target_author, target_excerpt = excluded.target_excerpt, side = excluded.side,
          line = excluded.line, projection = excluded.projection, margin = excluded.margin,
          hits_last10 = excluded.hits_last10, n_last10 = excluded.n_last10, comment = excluded.comment,
          sort = excluded.sort, created_at = now();          -- posted_at is kept
    out := out || jsonb_build_object('i', i, 'ok', true, 'projection', v -> 'projection', 'margin', v -> 'margin');
  end loop;
  return out;
end;
$$;

