-- 029: afternoon reply agent (2026-11-06, user). A claude.ai routine (~2 PM ET, no GitHub Actions minutes) finds X prop
-- posts and comments in r/sportsbook's "NBA Props Daily" thread, keeps only props OUR model agrees with, writes one
-- personal reply each (3-4 per platform per day) and submits them here. The user posts them by hand from the Content page.
--
--   content_agent_board(token, date)            today's players: latest live projection per market, P(play), status,
--                                               last 10 games per stat (the agent matches post players to player_key)
--   content_agent_check(token, date, props)     verdict per {player_key, market, side, line}: agrees + why
--   content_agent_submit_replies(token, date, replies)   re-checks every reply server-side, max 4 per platform per day
--   content_mark_reply_posted(...)              admins tick "posted" on the Content page
--
-- "Agrees" (same bar as a flagged edge): latest live projection for the game made before now, game not started,
-- projection on the post's side of the POST's line by >= v_edge_thresholds.proj_edge_min, P(play) >= 0.9, not low
-- confidence, not Questionable / Doubtful / Out. Read-only on model data. Same Vault token as the morning agent.
-- Needs 021 (content tables, has_role) and 007 (v_edge_thresholds). Re-runnable.

create table if not exists public.content_replies (
  reply_date     date not null,
  platform       text not null check (platform in ('x', 'reddit')),
  target_url     text not null,                       -- the tweet, or the Reddit comment (else the thread)
  target_author  text,
  target_excerpt text,                                -- the bit of their post we answer (<= 280 chars)
  player_key     text not null,
  player_name    text,
  market         text not null,
  side           text not null check (side in ('over', 'under')),
  line           numeric not null,                    -- THEIR line
  projection     numeric,                             -- ours, at submit time
  margin         numeric,
  hits_last10    int,
  n_last10       int,
  comment        text not null,
  sort           int not null default 0,
  created_at     timestamptz not null default now(),
  posted_at      timestamptz,
  primary key (reply_date, platform, target_url, player_key, market)
);

alter table public.content_replies enable row level security;
revoke all on public.content_replies from public, anon, authenticated;
grant select on public.content_replies to authenticated;
grant all on public.content_replies to service_role;
drop policy if exists "Admins read" on public.content_replies;
create policy "Admins read" on public.content_replies for select to authenticated
  using (public.has_role(auth.uid(), 'admin'));

-- ---------------------------------------------------------------- helpers (not granted)
create or replace function public.content_agent_ok(p_token text)
returns boolean
language sql
stable
security definer
set search_path = public, pg_catalog
as $$
  select coalesce((select p_token is not null and p_token = decrypted_secret
                   from vault.decrypted_secrets where name = 'content_agent_token'), false);
$$;
revoke all on function public.content_agent_ok(text) from public, anon, authenticated;

create or replace function public.content_reply_verdict(p_date date, p_player_key text, p_market text, p_side text,
                                                        p_line numeric, p_now timestamptz default now())
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_catalog
as $$
declare
  p     record;
  thr   numeric;
  proj  numeric;
  marg  numeric;
  l10   numeric[];
  hits  int;
  why   text[] := '{}';
begin
  select t.proj_edge_min into thr from v_edge_thresholds t where t.market = p_market;
  if thr is null then
    return jsonb_build_object('agrees', false, 'reason', 'market not supported (pts, reb, ast, fg3m, pra, pr, pa, ra)');
  end if;
  if p_side not in ('over', 'under') or p_line is null then
    return jsonb_build_object('agrees', false, 'reason', 'side must be over or under, line required');
  end if;
  select * into p from projections
  where run_kind = 'live' and game_date = p_date and player_key = p_player_key
    and asof_utc <= p_now and asof_utc < tip_utc
  order by asof_utc desc limit 1;
  if not found then
    return jsonb_build_object('agrees', false, 'reason', 'no projection for this player today');
  end if;
  proj := case p_market when 'pts' then p.proj_pts when 'reb' then p.proj_reb when 'ast' then p.proj_ast
                        when 'fg3m' then p.proj_fg3m when 'pra' then p.proj_pra when 'pr' then p.proj_pr
                        when 'pa' then p.proj_pa when 'ra' then p.proj_ra end;
  marg := case when p_side = 'over' then proj - p_line else p_line - proj end;

  select array_agg(v order by game_date desc) into l10 from (
    select g.game_date,
           case p_market when 'pts' then pg.pts when 'reb' then pg.oreb + pg.dreb when 'ast' then pg.ast
                         when 'fg3m' then pg.fg3m when 'pra' then pg.pts + pg.oreb + pg.dreb + pg.ast
                         when 'pr' then pg.pts + pg.oreb + pg.dreb when 'pa' then pg.pts + pg.ast
                         when 'ra' then pg.oreb + pg.dreb + pg.ast end::numeric as v
    from player_games pg join games g on g.game_id = pg.game_id
    where (pg.nba_player_id::text = p_player_key or 'e:' || pg.espn_player_id = p_player_key)
      and g.game_date < p_date and not pg.did_not_play and coalesce(pg.min, 0) > 0 and not pg.dq_flag
      and coalesce(g.season_type, '') <> 'preseason'
    order by g.game_date desc limit 10) x;
  select count(*) into hits from unnest(coalesce(l10, '{}')) v
  where case when p_side = 'over' then v > p_line else v < p_line end;

  if p.tip_utc <= p_now then why := why || 'game has started'::text; end if;
  if marg is null or marg < thr then
    why := why || format('model %s %s %s: projection %s, needs %s or more on that side',
                         case when marg is not null and marg > 0 then 'leans' else 'is not on' end, p_side, p_line,
                         round(proj, 1), thr)::text;
  end if;
  if p.p_play < 0.9 then why := why || format('P(play) %s < 0.9', round(p.p_play::numeric, 2))::text; end if;
  if p.confidence = 'low' then why := why || 'low confidence projection'::text; end if;
  if p.injury_status in ('Questionable', 'Doubtful', 'Out') then
    why := why || format('on the injury report: %s', p.injury_status)::text;
  end if;
  return jsonb_build_object(
    'agrees', cardinality(why) = 0, 'reason', array_to_string(why, '; '),
    'player_key', p.player_key, 'player_name', p.player_name, 'team', p.team, 'opp', p.opp, 'tip_utc', p.tip_utc,
    'market', p_market, 'side', p_side, 'line', p_line, 'projection', round(proj, 1), 'margin', round(marg, 1),
    'min_margin', thr, 'p_play', round(p.p_play::numeric, 2), 'confidence', p.confidence,
    'injury_status', p.injury_status, 'last10', to_jsonb(coalesce(l10, '{}')), 'hits_last10', hits,
    'n_last10', coalesce(cardinality(l10), 0), 'proj_mode', p.mode, 'proj_asof', p.asof_utc);
end;
$$;
revoke all on function public.content_reply_verdict(date, text, text, text, numeric, timestamptz) from public, anon, authenticated;

-- ---------------------------------------------------------------- agent RPCs (token, no service key)
create or replace function public.content_agent_board(p_token text, p_date date)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_catalog
as $$
begin
  if not public.content_agent_ok(p_token) then
    raise exception 'invalid token';
  end if;
  return (
    select coalesce(jsonb_agg(jsonb_build_object(
             'player_key', p.player_key, 'player_name', p.player_name, 'team', p.team, 'opp', p.opp,
             'tip_utc', p.tip_utc, 'started', p.tip_utc <= now(), 'p_play', round(p.p_play::numeric, 2),
             'confidence', p.confidence, 'injury_status', p.injury_status, 'proj_min', round(p.proj_min::numeric, 1),
             'proj', jsonb_build_object('pts', round(p.proj_pts::numeric, 1), 'reb', round(p.proj_reb::numeric, 1),
                                        'ast', round(p.proj_ast::numeric, 1), 'fg3m', round(p.proj_fg3m::numeric, 1),
                                        'pra', round(p.proj_pra::numeric, 1), 'pr', round(p.proj_pr::numeric, 1),
                                        'pa', round(p.proj_pa::numeric, 1), 'ra', round(p.proj_ra::numeric, 1)))
             order by p.tip_utc, p.team, p.proj_min desc), '[]'::jsonb)
    from (select distinct on (game_id, player_key) *
          from projections
          where run_kind = 'live' and game_date = p_date and asof_utc <= now() and asof_utc < tip_utc
          order by game_id, player_key, asof_utc desc) p
    where p.p_play > 0);
end;
$$;

create or replace function public.content_agent_check(p_token text, p_date date, p_props jsonb)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_catalog
as $$
begin
  if not public.content_agent_ok(p_token) then
    raise exception 'invalid token';
  end if;
  return (select coalesce(jsonb_agg(public.content_reply_verdict(p_date, e ->> 'player_key', e ->> 'market',
                                                                 e ->> 'side', (e ->> 'line')::numeric)), '[]'::jsonb)
          from jsonb_array_elements(coalesce(p_props, '[]'::jsonb)) e);
end;
$$;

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

revoke all on function public.content_agent_board(text, date) from public;
revoke all on function public.content_agent_check(text, date, jsonb) from public;
revoke all on function public.content_agent_submit_replies(text, date, jsonb) from public;
grant execute on function public.content_agent_board(text, date) to anon, authenticated, service_role;
grant execute on function public.content_agent_check(text, date, jsonb) to anon, authenticated, service_role;
grant execute on function public.content_agent_submit_replies(text, date, jsonb) to anon, authenticated, service_role;

-- ---------------------------------------------------------------- Content page: "posted" checkbox (admins)
create or replace function public.content_mark_reply_posted(p_reply_date date, p_platform text, p_target_url text,
                                                            p_player_key text, p_market text, p_posted boolean)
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
  update public.content_replies set posted_at = case when p_posted then now() end
  where reply_date = p_reply_date and platform = p_platform and target_url = p_target_url
    and player_key = p_player_key and market = p_market
  returning posted_at into v_at;
  return v_at;
end;
$$;
revoke all on function public.content_mark_reply_posted(date, text, text, text, text, boolean) from public, anon;
grant execute on function public.content_mark_reply_posted(date, text, text, text, text, boolean) to authenticated;
