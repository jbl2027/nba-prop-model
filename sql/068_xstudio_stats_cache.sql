-- 068: X Studio fix (2026-11-28, user: "i havent seen any change in content for x studio from the agent").
-- Cause: content_agent_stats (sql/034) scans v_edge_results_props ~25 times (~1.4 s each); called as anon it hits the
-- statement timeout every morning (HTTP 500, 57014), so the agent had no records and fell back to the one format it
-- could still build from the board: "top 5 projections" lists (0 likes in 9 posts, 11/19-11/28).
--   * ops.content_stats_cache + ops.content_stats_tick(): pg_cron builds the stats once a day from 08:30 ET (after
--     overnight grading) as postgres (no anon timeout); content_agent_stats returns the cached copy.
--   * One pass over the graded rows (temp CTE) instead of ~25 view scans; definitions fixed (record = every flag,
--     edge tier + best plays, since 2026-11-18; 034's text still said "best plays only").
--   * New blocks for charts and college content: nba_daily (units per day since public_from, for a line chart),
--     ncaab_top25 (power rankings, public), ncaab_movers_7d (biggest rank moves in the top 50 over 7 days).
--     No college record / ROI here: posts still never cite it.
--   * content_agent_submit_xposts accepts two chart cards: 'bars' and 'line' (cards.studio_card renders them).
-- Re-runnable. Needs 034, 039, 049.

create table if not exists ops.content_stats_cache (
  as_of     date primary key,
  stats     jsonb not null,
  built_utc timestamptz not null default now()
);

-- ---------------------------------------------------------------- one record block over _cs_rows (temp, built below)
create or replace function public.content_rec_t(p_from date, p_to date, p_side text default null, p_market text default null)
returns jsonb
language plpgsql
volatile
set search_path = public, pg_catalog
as $$
declare out jsonb;
begin
  select jsonb_build_object(
    'wins', count(*) filter (where result = 'win'),
    'losses', count(*) filter (where result = 'loss'),
    'pushes', count(*) filter (where result = 'push'),
    'units', round(coalesce(sum(profit), 0)::numeric, 1),
    'hit_pct', round((100.0 * count(*) filter (where result = 'win')
                      / nullif(count(*) filter (where result in ('win', 'loss')), 0))::numeric, 1),
    'roi_pct', round((100.0 * sum(profit) / nullif(count(*) filter (where result in ('win', 'loss')), 0))::numeric, 1),
    'close_moved_our_way_pct', round((100.0 * count(*) filter (where line_clv > 0 or (line_clv = 0 and price_clv > 0))
        / nullif(count(*) filter (where line_clv <> 0 or (line_clv = 0 and price_clv <> 0)), 0))::numeric, 1),
    'median_price', percentile_disc(0.5) within group (order by flag_price))
  into out
  from _cs_rows
  where game_date between p_from and p_to
    and (p_side is null or model_side = p_side) and (p_market is null or market = p_market);
  return out;
end;
$$;
revoke all on function public.content_rec_t(date, date, text, text) from public, anon, authenticated;

-- ---------------------------------------------------------------- the build (no token; not granted)
create or replace function public.content_stats_build(p_date date)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_catalog
as $$
declare
  last_d  date;
  mc      date := date '2026-11-08';
  live    date := coalesce((select public_from from edge_rule_config where id = 1), date '2026-11-19');
  out     jsonb;
begin
  create temp table if not exists _cs_rows on commit drop as
    select game_date, model_side, market, stat, player_name, book, flag_line, flag_price, actual, result, profit,
           line_clv, price_clv
    from v_edge_results_props where false;
  truncate _cs_rows;
  insert into _cs_rows
    select game_date, model_side, market, stat, player_name, book, flag_line, flag_price, actual, result, profit,
           line_clv, price_clv
    from v_edge_results_props
    where scope = 'best' and is_final and result in ('win', 'loss', 'push') and game_date < p_date;

  select max(game_date) into last_d from _cs_rows;
  if last_d is null then
    return jsonb_build_object('note', 'no graded games yet');
  end if;

  out := jsonb_build_object(
    'as_of', p_date, 'last_night', last_d,
    'definitions', 'NBA props record: every prop our edge rule flagged in the morning (edge tier + best plays, the full '
                   || 'board since 2026-11-18), each prop once at its best real-sportsbook offer, graded at the posted '
                   || 'line and price (1 unit, PrizePicks at -119). close_moved_our_way_pct = share of props whose closing '
                   || 'line or no-vig price moved toward our side, among those that moved. new_model_live = since the '
                   || 'upgraded rule went public; new_model_backtest = that rule on 2026-11-08..18 lines (never posted '
                   || 'then): say "backtest" whenever you cite it. nba_daily = units per day since new_model_live_since '
                   || '(cum = running total). ncaab_* = college power rankings (adjusted net rating = points per 100 '
                   || 'possessions better than an average D1 team). NEVER cite a college record or ROI.',
    'new_model_live_since', live,
    'new_model_live', public.content_rec_t(live, p_date - 1),
    'new_model_backtest', public.content_rec_t(mc, live - 1),
    'season', public.content_rec_t(date '2026-08-01', p_date - 1),
    'last_night_record', public.content_rec_t(last_d, last_d),
    'last_7_days', public.content_rec_t(p_date - 7, p_date - 1),
    'monte_carlo_since_nov_8', public.content_rec_t(mc, p_date - 1),
    'season_by_side', jsonb_build_object(
        'over', public.content_rec_t(date '2026-08-01', p_date - 1, 'over'),
        'under', public.content_rec_t(date '2026-08-01', p_date - 1, 'under')),
    'monte_carlo_by_side', jsonb_build_object(
        'over', public.content_rec_t(mc, p_date - 1, 'over'),
        'under', public.content_rec_t(mc, p_date - 1, 'under')),
    'monte_carlo_by_market', (select jsonb_object_agg(m, public.content_rec_t(mc, p_date - 1, null, m))
                              from unnest(array['pts', 'reb', 'ast', 'fg3m', 'pra', 'pr', 'pa', 'ra']) m),
    'props_graded_season', (select count(*) from _cs_rows),
    'winning_days_season', (select jsonb_build_object('up', count(*) filter (where u > 0), 'days', count(*))
                            from (select game_date, sum(profit) u from _cs_rows where result in ('win', 'loss')
                                  group by 1) d),
    'nba_daily', (select coalesce(jsonb_agg(jsonb_build_object('date', d, 'w', w, 'l', l, 'units', round(u, 2),
                                                               'cum', round(cum, 2)) order by d), '[]')
                  from (select d, w, l, u, sum(u) over (order by d) as cum
                        from (select game_date d, count(*) filter (where result = 'win') w,
                                     count(*) filter (where result = 'loss') l, sum(profit)::numeric u
                              from _cs_rows where game_date >= live group by 1) x0) x),
    'last_night_best_wins', (select coalesce(jsonb_agg(x order by (x->>'price')::numeric desc), '[]') from (
        select jsonb_build_object('player', player_name, 'pick', model_side || ' ' || flag_line || ' ' || stat,
                                  'price', flag_price, 'book', book, 'actual', actual) x
        from _cs_rows where game_date = last_d and result = 'win'
        order by flag_price desc, abs(actual - flag_line) desc limit 6) w),
    'last_night_worst_beats', (select coalesce(jsonb_agg(x), '[]') from (
        select jsonb_build_object('player', player_name, 'pick', model_side || ' ' || flag_line || ' ' || stat,
                                  'price', flag_price, 'actual', actual, 'missed_by', abs(actual - flag_line)) x
        from _cs_rows where game_date = last_d and result = 'loss'
        order by abs(actual - flag_line) asc limit 4) l),
    'public_top10', (select jsonb_build_object(
        'last_night', (select jsonb_build_object('wins', wins, 'losses', losses, 'pushes', pushes)
                       from v_public_prop_days where game_date = last_d),
        'season', jsonb_build_object('wins', sum(wins), 'losses', sum(losses), 'pushes', sum(pushes)))
      from v_public_prop_days where game_date < p_date),
    'ncaab_top25', (select coalesce(jsonb_agg(jsonb_build_object('rank', rank, 'team', t.location, 'abbr', v.abbr,
                                                                'net', net, 'adj_o', adj_o, 'adj_d', adj_d) order by rank), '[]')
                    from v_public_ncaab_ratings v left join ncaab_teams t on t.espn_team_id = v.team_id
                    where rank <= 25),
    'ncaab_movers_7d', (with cur as (select max(as_of) a from ncaab_team_ratings),
        r as (select team_id, as_of, rank() over (partition by as_of order by net desc) rk, net
              from ncaab_team_ratings, cur where as_of in (cur.a, cur.a - 7)),
        j as (select n.team_id, o.rk as rank_7d_ago, n.rk as rank_now, round((n.net - o.net)::numeric, 1) as net_change
              from r n join r o on o.team_id = n.team_id and o.as_of = n.as_of - 7, cur
              where n.as_of = cur.a and (n.rk <= 50 or o.rk <= 50))
        select coalesce(jsonb_agg(jsonb_build_object('team', t.location, 'rank_now', rank_now, 'rank_7d_ago', rank_7d_ago,
                                                     'net_change', net_change) order by abs(rank_now - rank_7d_ago) desc), '[]')
        from (select * from j order by abs(rank_now - rank_7d_ago) desc limit 12) j
        left join ncaab_teams t on t.espn_team_id = j.team_id));
  return out;
end;
$$;
revoke all on function public.content_stats_build(date) from public, anon, authenticated;

-- ---------------------------------------------------------------- daily cache (pg_cron, runs as postgres: no anon timeout)
create or replace function ops.content_stats_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = ops, public, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d  date := et::date;
begin
  if et::time < '08:30' then
    return 'before 08:30 ET';
  end if;
  if exists (select 1 from ops.content_stats_cache where as_of = d
             and built_utc at time zone 'America/New_York' >= d + time '08:30') then
    return 'cached';
  end if;
  insert into ops.content_stats_cache (as_of, stats, built_utc)
  values (d, public.content_stats_build(d), now())
  on conflict (as_of) do update set stats = excluded.stats, built_utc = excluded.built_utc;
  delete from ops.content_stats_cache where as_of < d - 14;
  return 'built ' || d;
end;
$$;

do $$ begin perform cron.unschedule('nbaprops-content-stats'); exception when others then null; end $$;
select cron.schedule('nbaprops-content-stats', '*/15 * * * *', $c$select ops.content_stats_tick()$c$);

-- ---------------------------------------------------------------- the agent RPC: cached copy (build only if missing)
create or replace function public.content_agent_stats(p_token text, p_date date)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_catalog
as $$
declare out jsonb;
begin
  if not public.content_agent_ok(p_token) then
    raise exception 'invalid token';
  end if;
  select stats into out from ops.content_stats_cache where as_of = p_date;
  if out is null then
    select stats || jsonb_build_object('stale_note', 'cached for ' || as_of || ', today''s build not ready yet')
    into out from ops.content_stats_cache where as_of < p_date order by as_of desc limit 1;
  end if;
  return coalesce(out, public.content_stats_build(p_date));
end;
$$;
revoke all on function public.content_agent_stats(text, date) from public;
grant execute on function public.content_agent_stats(text, date) to anon, authenticated, service_role;

-- ---------------------------------------------------------------- chart cards (039's submit + 'bars' / 'line')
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
    elsif c is not null and coalesce(c ->> 'type', '') not in ('stats', 'list', 'bars', 'line') then
      err := 'card.type must be stats, list, bars or line';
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
    elsif c is not null and c ->> 'type' = 'bars' and (jsonb_typeof(c -> 'rows') <> 'array'
          or jsonb_array_length(c -> 'rows') not between 2 and 12
          or exists (select 1 from jsonb_array_elements(c -> 'rows') s
                     where char_length(coalesce(s ->> 'label', '')) not between 1 and 24
                        or jsonb_typeof(s -> 'value') <> 'number'
                        or char_length(coalesce(s ->> 'display', '')) > 12)) then
      err := 'card.rows (bars): 2-12 items {label <= 24 chars, value = number, display <= 12 chars optional}';
    elsif c is not null and c ->> 'type' = 'line' and (jsonb_typeof(c -> 'points') <> 'array'
          or jsonb_array_length(c -> 'points') not between 2 and 60
          or exists (select 1 from jsonb_array_elements(c -> 'points') s
                     where char_length(coalesce(s ->> 'x', '')) not between 1 and 10
                        or jsonb_typeof(s -> 'y') <> 'number')
          or char_length(coalesce(c ->> 'y_label', '')) > 24) then
      err := 'card.points (line): 2-60 items {x <= 10 chars, y = number}; y_label <= 24 chars';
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

-- Check (SQL editor):
--   select ops.content_stats_tick();                       -- 'built <today>' (after 08:30 ET) or 'cached'
--   select as_of, built_utc, jsonb_pretty(stats -> 'nba_daily'), stats -> 'ncaab_movers_7d' from ops.content_stats_cache;
