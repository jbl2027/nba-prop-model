-- 034: X Studio (2026-11-11, user): a claude.ai routine (~10:15 AM ET, X connector, no GitHub Actions minutes) studies
-- what is performing for sports-betting tool / model accounts on X, then writes 1-4 original posts in those styles with
-- OUR real numbers. The user posts them by hand from the Content page (section "X Studio", slot 'studio').
--   content_agent_stats(token, date)              our records as of `date` (graded games before it), read-only
--   content_agent_submit_xposts(token, date, posts)   checks + stores up to 4 posts: slot 'studio', name x_studio_N
-- posts: [{"text": "...", "post_at": "HH:MI" ET, "media": "what to attach / link-in-reply note", "style": "..."}]
-- Same Vault token as the other agents (content_agent_ok, sql/029). Needs 021 / 023 / 026 / 029. Re-runnable.

alter table public.content_posts drop constraint if exists content_posts_slot_check;
alter table public.content_posts add constraint content_posts_slot_check
  check (slot in ('picks', 'results', 'sheet', 'studio'));

-- ---------------------------------------------------------------- one record block (not granted)
create or replace function public.content_record(p_from date, p_to date, p_side text default null,
                                                 p_market text default null)
returns jsonb
language sql
stable
security definer
set search_path = public, pg_catalog
as $$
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
  from v_edge_results_props
  where scope = 'best' and is_final and result in ('win', 'loss', 'push')
    and (edge_rule = 'v1' or best_play)        -- edge rule v2 (sql/042): the record counts best plays only
    and game_date between p_from and p_to
    and (p_side is null or model_side = p_side) and (p_market is null or market = p_market);
$$;
revoke all on function public.content_record(date, date, text, text) from public, anon, authenticated;

-- ---------------------------------------------------------------- agent RPCs (token, no service key)
create or replace function public.content_agent_stats(p_token text, p_date date)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_catalog
as $$
declare
  last_d date;
  mc     date := date '2026-11-08';            -- Monte Carlo (M8) live from this slate
  out    jsonb;
begin
  if not public.content_agent_ok(p_token) then
    raise exception 'invalid token';
  end if;
  select max(game_date) into last_d from v_edge_results_props
  where scope = 'best' and is_final and result in ('win', 'loss', 'push') and game_date < p_date;
  if last_d is null then
    return jsonb_build_object('note', 'no graded games yet');
  end if;
  out := jsonb_build_object(
    'as_of', p_date, 'last_night', last_d,
    'definitions', 'Morning picks, each prop once at its best real-sportsbook offer, graded at the posted line and price '
                   || '(1 unit, PrizePicks at -119). close_moved_our_way_pct = share of props whose closing line or '
                   || 'no-vig price moved toward our side, among those that moved. Monte Carlo model live since 2026-11-08. '
                   || 'Upgraded edge model since 2026-11-19: the record counts BEST PLAYS only. Results 2026-11-08 to '
                   || '2026-11-18 are a BACKTEST of the new rule on the lines available each morning (not posted then): '
                   || 'say "backtest" whenever you cite them, and never present them as live results.',
    'new_model_live_since', (select public_from from edge_rule_config where id = 1),
    'new_model_live', public.content_record(coalesce((select public_from from edge_rule_config where id = 1), p_date), p_date - 1),
    'new_model_backtest', public.content_record(mc, coalesce((select public_from from edge_rule_config where id = 1), p_date) - 1),
    'season', public.content_record(date '2026-08-01', p_date - 1),
    'last_night_record', public.content_record(last_d, last_d),
    'last_7_days', public.content_record(p_date - 7, p_date - 1),
    'monte_carlo_since_nov_8', public.content_record(mc, p_date - 1),
    'season_by_side', jsonb_build_object('over', public.content_record(date '2026-08-01', p_date - 1, 'over'),
                                         'under', public.content_record(date '2026-08-01', p_date - 1, 'under')),
    'monte_carlo_by_side', jsonb_build_object('over', public.content_record(mc, p_date - 1, 'over'),
                                              'under', public.content_record(mc, p_date - 1, 'under')),
    'monte_carlo_by_market', (select jsonb_object_agg(m, public.content_record(mc, p_date - 1, null, m))
                              from unnest(array['pts', 'reb', 'ast', 'fg3m', 'pra', 'pr', 'pa', 'ra']) m),
    'props_graded_season', (select count(*) from v_edge_results_props where scope = 'best' and is_final and (edge_rule = 'v1' or best_play)
                              and result in ('win', 'loss', 'push') and game_date < p_date),
    'winning_days_season', (select jsonb_build_object('up', count(*) filter (where u > 0), 'days', count(*))
                            from (select game_date, sum(profit) u from v_edge_results_props
                                  where scope = 'best' and is_final and (edge_rule = 'v1' or best_play) and result in ('win', 'loss')
                                    and game_date < p_date group by 1) d),
    'last_night_best_wins', (select coalesce(jsonb_agg(x order by (x->>'price')::numeric desc), '[]') from (
        select jsonb_build_object('player', player_name, 'pick', model_side || ' ' || flag_line || ' ' || stat,
                                  'price', flag_price, 'book', book, 'actual', actual) x
        from v_edge_results_props where scope = 'best' and is_final and (edge_rule = 'v1' or best_play) and game_date = last_d and result = 'win'
        order by flag_price desc, abs(actual - flag_line) desc limit 6) w),
    'last_night_worst_beats', (select coalesce(jsonb_agg(x), '[]') from (
        select jsonb_build_object('player', player_name, 'pick', model_side || ' ' || flag_line || ' ' || stat,
                                  'price', flag_price, 'actual', actual, 'missed_by', abs(actual - flag_line)) x
        from v_edge_results_props where scope = 'best' and is_final and (edge_rule = 'v1' or best_play) and game_date = last_d and result = 'loss'
        order by abs(actual - flag_line) asc limit 4) l),
    'public_top10', (select jsonb_build_object(
        'last_night', (select jsonb_build_object('wins', wins, 'losses', losses, 'pushes', pushes)
                       from v_public_prop_days where game_date = last_d),
        'season', jsonb_build_object('wins', sum(wins), 'losses', sum(losses), 'pushes', sum(pushes)))
      from v_public_prop_days where game_date < p_date));
  return out;
end;
$$;

create or replace function public.content_agent_submit_xposts(p_token text, p_date date, p_posts jsonb)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_catalog
as $$
declare
  e   jsonb;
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
    err := null;
    if t = '' then err := 'empty text';
    elsif char_length(t) > 280 then err := format('over 280 characters (%s)', char_length(t));
    elsif t ~* '(https?://|www\.|\.com\M)' then err := 'no links in the post: put "link in reply" in media';
    elsif t ~* '\m(lock|locks|guarantee[ds]?|can''?t lose|free money|sure thing|max bet)\M' then err := 'banned hype word';
    elsif t ~ '\*\*' then err := 'no ** bold (use Unicode bold if needed)';
    elsif coalesce(e ->> 'post_at', '') !~ '^\d{2}:\d{2}$' then err := 'post_at must be HH:MI (ET)';
    end if;
    if err is not null then
      out := out || jsonb_build_object('i', i, 'ok', false, 'error', err);
      continue;
    end if;
    n := n + 1;
    insert into content_posts (post_date, slot, name, platform, title, body, sort, post_at, created_at)
    values (p_date, 'studio', 'x_studio_' || n, 'x', nullif(btrim(coalesce(e ->> 'media', '')), ''), t, n,
            e ->> 'post_at', now())
    on conflict (post_date, slot, name, platform) do update
      set title = excluded.title, body = excluded.body, sort = excluded.sort, post_at = excluded.post_at,
          created_at = now();                       -- posted_at kept
    out := out || jsonb_build_object('i', i, 'ok', true, 'name', 'x_studio_' || n);
  end loop;
  -- a resubmission with fewer posts drops the leftovers (never ones already posted)
  delete from content_posts where post_date = p_date and slot = 'studio' and posted_at is null
    and coalesce(nullif(regexp_replace(name, '\D', '', 'g'), ''), '0')::int > n;
  return out;
end;
$$;

revoke all on function public.content_agent_stats(text, date) from public;
revoke all on function public.content_agent_submit_xposts(text, date, jsonb) from public;
grant execute on function public.content_agent_stats(text, date) to anon, authenticated, service_role;
grant execute on function public.content_agent_submit_xposts(text, date, jsonb) to anon, authenticated, service_role;
