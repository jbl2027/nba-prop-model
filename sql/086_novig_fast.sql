-- 086: Novig every 5 minutes + nightly cleanup + stricter bot limits (2026-12-21, user: "shouldnt we scan more often,
-- and maybe we can delete anything every night that we dont need ... make some guardrail so we arent betting on the same
-- player or bet multiple times a day"). Needs sql/085.
--
-- Split of work (no extra GitHub Actions minutes):
--   * hourly lines.yml run (nbaprops/novig.py): full board + our fair price per market (novig_markets.fair_over /
--     model_over / push_p / n_books / priced_at) + player gates (p_play, confidence, injury_status). Fair prices only
--     change when the sportsbook lines (hourly prop_lines) or projections change, so hourly is enough for them.
--   * pg_cron every minute -> ops.novig_tick(): every `scan_minutes` (5) from 10:00 ET until the last tip it pulls
--     Novig's PUBLIC catalog for today's props (4 requests, pg_net, no key), refreshes prices on known markets,
--     stores price changes in novig_quotes, then runs the bot (public.novig_bot_decide).
--   * The bot lives here ONCE (hourly run and 5-minute scans call the same function). shadow = fill simulated at the top
--     of the real book (best level only: conservative); paper / production = status 'pending', sent by the Python run.
--   * ops.novig_cleanup() nightly (pg_cron 09:40 UTC = 4:40 / 5:40 AM ET).
-- Rollback: select cron.unschedule('nbaprops-novig-fast'); select cron.unschedule('nbaprops-novig-cleanup');

-- ---------------------------------------------------------------- columns
alter table public.novig_markets
  add column if not exists tip_utc        timestamptz,
  add column if not exists fair_over      double precision,    -- sportsbook consensus at the strike, P(over | no push)
  add column if not exists model_over     double precision,    -- v2 probability (consensus + model shift)
  add column if not exists push_p         double precision,
  add column if not exists n_books        int,
  add column if not exists priced_at      timestamptz,
  add column if not exists p_play         double precision,
  add column if not exists confidence     text,
  add column if not exists injury_status  text,
  add column if not exists quoted_at      timestamptz;         -- last time prices were refreshed (hourly or 5-min scan)

alter table public.novig_bot_config
  add column if not exists max_bets_per_day  int not null default 40,   -- filled bets per ET day
  add column if not exists max_bets_per_game int not null default 4,    -- different players per game
  add column if not exists max_fair_age_min  int not null default 90,   -- fair price must be this fresh
  add column if not exists scan_minutes      int not null default 5;

-- Volume (user 2026-12-21: "isnt volume the name of the game"): regular markets too (they settle like a sportsbook prop:
-- void if he never plays, live if he plays a second; protected = also FMV if he sits the 2nd half). On 12/21 about 5
-- protected vs 70-100 regular sides cleared 4.5% EV per run. Caps sized for the shadow test; reset before real money.
update public.novig_bot_config
   set protected_only = false, max_bets_per_day = 40, max_bets_per_game = 4, max_orders_per_run = 15,
       daily_risk_pct = 0.20, max_open_pct = 0.30, max_game_pct = 0.04, updated_at = now()
 where id = 1;

-- ---------------------------------------------------------------- 5-minute scan requests
create table if not exists ops.novig_fetches (
  request_id    bigint primary key,
  part          text not null,
  requested_utc timestamptz not null,
  status_code   int,
  parsed_utc    timestamptz,
  n_items       int,
  n_changed     int
);

-- ---------------------------------------------------------------- parse one catalog response
create or replace function ops.novig_parse(p jsonb, p_fetched timestamptz)
returns int[]
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare n_items int; n_chg int;
begin
  create temp table if not exists _nv (market_id text primary key, st text, ob double precision, obq int,
                                       ub double precision, ubq int, ol double precision, vol bigint, oi int) on commit drop;
  truncate _nv;
  insert into _nv
  select x->>'marketId', x->>'status',
         (ov->'bid'->>'price')::double precision, (ov->'bid'->>'qty')::int,
         (un->'bid'->>'price')::double precision, (un->'bid'->>'qty')::int,
         (ov->>'last')::double precision, (x->>'volume')::bigint, (x->>'openInterest')::int
  from jsonb_array_elements(coalesce(p->'items', '[]'::jsonb)) x
  cross join lateral (select o from jsonb_array_elements(x->'outcomes') o where o->>'side' = 'OVER' limit 1) a(ov)
  cross join lateral (select o from jsonb_array_elements(x->'outcomes') o where o->>'side' = 'UNDER' limit 1) b(un)
  on conflict (market_id) do nothing;
  get diagnostics n_items = row_count;

  -- price history: a price / status change, or anything in the final 30 min (closing)
  insert into novig_quotes (market_id, fetched_at, over_bid, over_bid_qty, under_bid, under_bid_qty, over_last, volume,
                            open_interest, status, is_closing)
  select v.market_id, p_fetched, v.ob, v.obq, v.ub, v.ubq, v.ol, v.vol, v.oi, v.st,
         coalesce(m.tip_utc, m.starts_utc) - p_fetched <= interval '30 minutes'
  from _nv v join novig_markets m on m.market_id = v.market_id
  where m.over_bid is distinct from v.ob or m.under_bid is distinct from v.ub or m.status is distinct from v.st
     or coalesce(m.tip_utc, m.starts_utc) - p_fetched <= interval '30 minutes';
  get diagnostics n_chg = row_count;

  update novig_markets m
     set over_bid = v.ob, over_bid_qty = v.obq, under_bid = v.ub, under_bid_qty = v.ubq, over_last = v.ol,
         volume = v.vol, open_interest = v.oi, status = v.st, quoted_at = p_fetched, last_seen = p_fetched
    from _nv v
   where m.market_id = v.market_id;
  return array[n_items, n_chg];
end;
$$;

-- ---------------------------------------------------------------- the grid helpers
create or replace function ops.novig_grid_up(p double precision)
returns double precision language sql immutable as $$
  select case when m >= 999 then null
              when m < 50 or m >= 950 then (m + 1) / 1000.0
              else (m + 5 - m % 5) / 1000.0 end
  from (select round(p * 1000)::int as m) s
$$;

-- highest grid price >= p_start (<= p_cap) still clearing p_min_ev: the IOC limit
create or replace function ops.novig_limit(p_win double precision, p_coef double precision, p_min_ev double precision,
                                           p_start double precision, p_cap double precision)
returns double precision language plpgsql immutable as $$
declare x double precision := p_start; best double precision;
begin
  while x is not null and x <= p_cap + 1e-9 loop
    exit when p_win / (x + coalesce(p_coef, 0) * x * (1 - x)) - 1 < p_min_ev;
    best := x;
    x := ops.novig_grid_up(x);
  end loop;
  return best;
end;
$$;

-- ---------------------------------------------------------------- the bot (one implementation)
create or replace function public.novig_bot_decide(p_now timestamptz default now())
returns jsonb
language plpgsql security definer
set search_path = public, ops, pg_catalog
as $$
declare
  c        novig_bot_config%rowtype;
  d        date := (p_now at time zone 'America/New_York')::date;
  bank     double precision;
  day_risk double precision; open_risk double precision;
  n_day    int;
  r        record;
  coef     double precision; cst double precision; f double precision;
  stake    double precision; room double precision; lim double precision;
  qty      int; got int;
  g_risk   double precision; g_n int;
  n_cand   int := 0; n_ord int := 0; n_fill int := 0; spent double precision := 0;
  blocked  jsonb := '{}'::jsonb;
begin
  select * into c from novig_bot_config where id = 1;
  if not found or not c.enabled then return jsonb_build_object('env', coalesce(c.env, '-'), 'summary', 'disabled'); end if;

  select c.bankroll + coalesce(sum(o.pnl), 0) into bank from novig_bot_orders o where o.env = c.env;
  bank := coalesce(bank, c.bankroll);
  select coalesce(sum(o.cost + o.fee) filter (where o.et_date = d), 0),
         coalesce(sum(o.cost + o.fee) filter (where o.result = 'open'), 0),
         count(*) filter (where o.et_date = d and (o.filled_qty > 0 or o.status in ('pending', 'placed')))
    into day_risk, open_risk, n_day
  from novig_bot_orders o where o.env = c.env;

  for r in
    with s as (
      select m.*, x.side, x.ask, x.ask_qty, x.outcome_id, x.pm, x.pf,
             coalesce(m.fee_pre, 0) * x.ask * (1 - x.ask) as fee_c,
             extract(epoch from coalesce(m.tip_utc, m.starts_utc) - p_now) / 60 as mins
      from novig_markets m
      cross join lateral (values
        ('over',  round((1 - m.under_bid)::numeric, 3)::double precision, m.under_bid_qty, m.over_outcome,  m.model_over,     m.fair_over),
        ('under', round((1 - m.over_bid)::numeric, 3)::double precision,  m.over_bid_qty,  m.under_outcome, 1 - m.model_over, 1 - m.fair_over)
      ) x(side, ask, ask_qty, outcome_id, pm, pf)
      where m.et_date = d and m.player_key is not null and m.game_id is not null
        and m.priced_at > p_now - make_interval(mins => c.max_fair_age_min)
        and m.status = 'OPEN' and (m.protected or not c.protected_only)
        and x.ask is not null and coalesce(x.ask_qty, 0) > 0 and x.pm is not null and x.pf is not null
    )
    select s.*, s.pm / (s.ask + s.fee_c) - 1 as ev, s.pf / (s.ask + s.fee_c) - 1 as ev_fair
    from s
    where s.mins >= c.min_mins_to_tip
      and s.ask between c.min_price and c.max_price
      and coalesce(s.n_books, 0) >= c.min_books
      and coalesce(s.p_play, 0) >= c.min_pplay and coalesce(s.confidence, '') <> 'low'
      and coalesce(nullif(trim(s.injury_status), ''), 'Available') = 'Available'
      and s.pm / (s.ask + s.fee_c) - 1 >= c.min_ev
      and s.pf / (s.ask + s.fee_c) - 1 >= c.min_ev_fair
      and s.pf - (s.ask + s.fee_c) <= c.max_gap
    order by s.pm / (s.ask + s.fee_c) - 1 desc
  loop
    n_cand := n_cand + 1;
    -- one bet per PLAYER per day (any market, any side, any strike; an unfilled shadow attempt is not a bet)
    if exists (select 1 from novig_bot_orders o where o.env = c.env and o.et_date = d and o.player_key = r.player_key
               and (o.filled_qty > 0 or o.status in ('pending', 'placed'))) then
      blocked := jsonb_set(blocked, '{player_done}', to_jsonb(coalesce((blocked->>'player_done')::int, 0) + 1)); continue;
    end if;
    if n_day >= c.max_bets_per_day then
      blocked := jsonb_set(blocked, '{day_cap}', to_jsonb(coalesce((blocked->>'day_cap')::int, 0) + 1)); exit;
    end if;
    if n_ord >= c.max_orders_per_run then
      blocked := jsonb_set(blocked, '{run_cap}', to_jsonb(coalesce((blocked->>'run_cap')::int, 0) + 1)); exit;
    end if;
    select coalesce(sum(o.cost + o.fee), 0), count(distinct o.player_key) filter (where o.filled_qty > 0 or o.status in ('pending', 'placed'))
      into g_risk, g_n
    from novig_bot_orders o where o.env = c.env and o.et_date = d and o.game_id = r.game_id;
    if g_n >= c.max_bets_per_game then
      blocked := jsonb_set(blocked, '{game_cap}', to_jsonb(coalesce((blocked->>'game_cap')::int, 0) + 1)); continue;
    end if;

    coef := coalesce(r.fee_pre, 0);
    cst := r.ask + r.fee_c;
    f := greatest(0, (r.pm - cst) / (1 - cst));
    stake := bank * least(c.kelly_frac * f, c.max_stake_pct);
    room := least(bank * c.daily_risk_pct - day_risk, bank * c.max_open_pct - open_risk, bank * c.max_game_pct - g_risk);
    stake := least(stake, room);
    if stake < c.min_order_dollars then
      blocked := jsonb_set(blocked, '{risk_caps}', to_jsonb(coalesce((blocked->>'risk_caps')::int, 0) + 1)); continue;
    end if;
    lim := ops.novig_limit(r.pm, coef, c.min_ev, r.ask, c.max_price);
    if lim is null then continue; end if;
    qty := floor(stake / ((lim + coef * lim * (1 - lim)) * 0.01));
    if qty < 1 then continue; end if;

    if c.env = 'shadow' then
      got := least(qty, r.ask_qty);                -- top of the real book only (conservative)
      insert into novig_bot_orders (env, created_at, et_date, game_id, tip_utc, player_key, player_name, market, side, strike,
                                    market_id, outcome_id, protected, decision, limit_price, qty_req, client_id, status,
                                    filled_qty, cost, fee, raw)
      values (c.env, p_now, d, r.game_id, coalesce(r.tip_utc, r.starts_utc), r.player_key, r.player_name, r.market, r.side,
              r.strike, r.market_id, r.outcome_id, r.protected,
              jsonb_build_object('ask', r.ask, 'ask_qty', r.ask_qty, 'fee_coef', coef, 'fair', r.pf, 'model_p', r.pm,
                                 'push', r.push_p, 'n_books', r.n_books, 'ev', r.ev, 'ev_fair', r.ev_fair, 'kelly', f,
                                 'stake', stake, 'bankroll', bank, 'mins_to_tip', r.mins, 'priced_at', r.priced_at,
                                 'quoted_at', r.quoted_at),
              lim, qty, gen_random_uuid(), 'sim', got, round((got * r.ask * 0.01)::numeric, 5),
              round((got * coef * r.ask * (1 - r.ask) * 0.01)::numeric, 5), jsonb_build_object('fill', 'top_of_book'));
      spent := got * cst * 0.01;
      n_fill := n_fill + 1;
    else
      insert into novig_bot_orders (env, created_at, et_date, game_id, tip_utc, player_key, player_name, market, side, strike,
                                    market_id, outcome_id, protected, decision, limit_price, qty_req, client_id, status)
      values (c.env, p_now, d, r.game_id, coalesce(r.tip_utc, r.starts_utc), r.player_key, r.player_name, r.market, r.side,
              r.strike, r.market_id, r.outcome_id, r.protected,
              jsonb_build_object('ask', r.ask, 'ask_qty', r.ask_qty, 'fee_coef', coef, 'fair', r.pf, 'model_p', r.pm,
                                 'push', r.push_p, 'n_books', r.n_books, 'ev', r.ev, 'ev_fair', r.ev_fair, 'kelly', f,
                                 'stake', stake, 'bankroll', bank, 'mins_to_tip', r.mins),
              lim, qty, gen_random_uuid(), 'pending');
      spent := qty * (lim + coef * lim * (1 - lim)) * 0.01;     -- reserve the worst case until the executor fills it
    end if;
    n_ord := n_ord + 1; n_day := n_day + 1;
    day_risk := day_risk + spent; open_risk := open_risk + spent;
  end loop;
  return jsonb_build_object('env', c.env, 'bankroll', round(bank::numeric, 2), 'candidates', n_cand, 'orders', n_ord,
                            'filled', n_fill, 'blocked', blocked,
                            'summary', format('%s candidates, %s orders, %s bets today (cap %s), bankroll $%s',
                                              n_cand, n_ord, n_day, c.max_bets_per_day, round(bank::numeric, 2)));
end;
$$;

-- ---------------------------------------------------------------- the 5-minute scan
create or replace function ops.novig_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et     timestamp := p_now at time zone 'America/New_York';
  d      date := et::date;
  c      novig_bot_config%rowtype;
  r      record;
  res    int[];
  n_parse int := 0; n_req int := 0;
  bot    jsonb;
  end_ms bigint;
  rid    bigint;
  part   text;
  types  text;
begin
  select * into c from novig_bot_config where id = 1;
  -- a. parse arrived responses (lost after 10 min)
  for r in select f.request_id, f.requested_utc, h.status_code, h.content
           from ops.novig_fetches f left join net._http_response h on h.id = f.request_id
           where f.parsed_utc is null and (h.id is not null or f.requested_utc < p_now - interval '10 minutes')
           order by f.requested_utc loop
    res := null;
    if r.status_code = 200 then
      begin
        res := ops.novig_parse(r.content::jsonb, r.requested_utc);
      exception when others then
        raise warning 'ops.novig_tick: parse failed: %', sqlerrm;
      end;
    end if;
    update ops.novig_fetches set status_code = coalesce(r.status_code, 0), parsed_utc = p_now,
                                 n_items = res[1], n_changed = res[2]
     where request_id = r.request_id;
    if res is not null then n_parse := n_parse + 1; end if;
  end loop;

  -- b. bot on the fresh prices
  if n_parse > 0 then
    begin
      bot := public.novig_bot_decide(p_now);
    exception when others then
      raise warning 'ops.novig_tick: bot failed: %', sqlerrm;
    end;
  end if;

  -- c. next scan: 10:00 ET until the last tip, every scan_minutes, only once the hourly run has priced today's board
  if et::time >= time '10:00'
     and exists (select 1 from novig_markets m where m.et_date = d and m.priced_at is not null
                 and coalesce(m.tip_utc, m.starts_utc) > p_now + interval '3 minutes')
     and not exists (select 1 from ops.novig_fetches f where f.parsed_utc is null)
     and coalesce((select max(f.requested_utc) from ops.novig_fetches f), '-infinity'::timestamptz)
         <= p_now - make_interval(mins => coalesce(c.scan_minutes, 5)) + interval '30 seconds' then
    end_ms := (extract(epoch from ((d + 1)::timestamp + time '06:00') at time zone 'America/New_York') * 1000)::bigint;
    -- 4 requests of ~2,500 markets (Novig pages at 5,000); protected parts only when the bot is protected-only
    foreach part in array case when c.protected_only then array['singles_p', 'combos_p']
                               else array['singles_p', 'combos_p', 'singles', 'combos'] end loop
      types := case part
                 when 'singles_p' then 'POINTS_PROTECTED,REBOUNDS_PROTECTED,ASSISTS_PROTECTED,THREE_POINTERS_MADE_PROTECTED'
                 when 'combos_p'  then 'POINTS_REBOUNDS_ASSISTS_PROTECTED,POINTS_REBOUNDS_PROTECTED,POINTS_ASSISTS_PROTECTED,REBOUNDS_ASSISTS_PROTECTED'
                 when 'singles'   then 'POINTS,REBOUNDS,ASSISTS,THREE_POINTERS_MADE'
                 else 'POINTS_REBOUNDS_ASSISTS,POINTS_REBOUNDS,POINTS_ASSISTS,REBOUNDS_ASSISTS' end;
      rid := net.http_get(
        url := 'https://api.novig.com/v3/public/catalog/markets',
        params := jsonb_build_object('league', 'NBA', 'eventStatus', 'OPEN_PREGAME', 'marketType', types,
                                     'startsBefore', end_ms::text, 'limit', '5000'),
        timeout_milliseconds := 30000);
      insert into ops.novig_fetches (request_id, part, requested_utc) values (rid, part, p_now);
      n_req := n_req + 1;
    end loop;
  end if;
  return format('parsed %s, requested %s, bot %s', n_parse, n_req, coalesce(bot->>'summary', '-'));
end;
$$;

-- ---------------------------------------------------------------- nightly cleanup
create or replace function ops.novig_cleanup(p_now timestamptz default now())
returns jsonb
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  d  date := (p_now at time zone 'America/New_York')::date;
  n1 int; n2 int; n3 int; n4 int; n5 int; n6 int;
begin
  perform public.novig_bot_grade();
  -- evals before yesterday: keep only the best-EV row per (day, market, side) = the day's best chance at that bet
  delete from novig_evals e
   where e.et_date < d - 1
     and e.id not in (select distinct on (x.et_date, x.market_id, x.side) x.id from novig_evals x
                      where x.et_date < d - 1 order by x.et_date, x.market_id, x.side, x.ev desc nulls last, x.id);
  get diagnostics n1 = row_count;
  delete from novig_evals where et_date < d - 45;
  get diagnostics n2 = row_count;
  -- markets before yesterday that were never +EV and never bet: gone (their quotes cascade)
  delete from novig_markets m
   where m.et_date < d - 1
     and not exists (select 1 from novig_bot_orders o where o.market_id = m.market_id)
     and not exists (select 1 from novig_evals e where e.market_id = m.market_id);
  get diagnostics n3 = row_count;
  -- the markets kept: only their closing snapshot rows (and every row of markets the bot bet)
  delete from novig_quotes q
   using novig_markets m
   where q.market_id = m.market_id and m.et_date < d - 1 and not q.is_closing
     and not exists (select 1 from novig_bot_orders o where o.market_id = m.market_id);
  get diagnostics n4 = row_count;
  -- after 45 days only markets the bot bet stay
  delete from novig_markets m
   where m.et_date < d - 45 and not exists (select 1 from novig_bot_orders o where o.market_id = m.market_id);
  get diagnostics n5 = row_count;
  delete from ops.novig_fetches where requested_utc < p_now - interval '3 days';
  delete from novig_runs where run_at < p_now - interval '30 days';
  get diagnostics n6 = row_count;
  return jsonb_build_object('evals_collapsed', n1, 'evals_old', n2, 'markets_unused', n3, 'quotes_trimmed', n4,
                            'markets_old', n5, 'runs_old', n6);
end;
$$;

-- ---------------------------------------------------------------- lock down + schedule
revoke all on function public.novig_bot_decide(timestamptz) from public, anon, authenticated;
grant execute on function public.novig_bot_decide(timestamptz) to service_role;
revoke all on function ops.novig_tick(timestamptz), ops.novig_cleanup(timestamptz), ops.novig_parse(jsonb, timestamptz)
  from public, anon, authenticated;

select cron.unschedule(jobid) from cron.job where jobname in ('nbaprops-novig-fast', 'nbaprops-novig-cleanup');
select cron.schedule('nbaprops-novig-fast', '* * * * *', 'select ops.novig_tick()');
select cron.schedule('nbaprops-novig-cleanup', '40 9 * * *', 'select ops.novig_cleanup()');

-- Checks:
--   select part, requested_utc, status_code, n_items, n_changed from ops.novig_fetches order by requested_utc desc limit 10;
--   select * from v_novig_bot order by et_date desc;
--   select ops.novig_cleanup();   -- by hand
