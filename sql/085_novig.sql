-- 085: Novig exchange collection + paper bot (2026-12-21, user: "collect novig odds thru the day ... a bot that places
-- bets ... calculate the fee ... rules and guardrails"). nbaprops/novig.py, scripts/novig.py, docs/NOVIG_BOT.md.
--
-- Separate from every sportsbook table: Novig rows never enter prop_lines, the consensus, flags, the record or the site.
-- Collection: each lines.yml run reads Novig's PUBLIC catalog (no key, no PropLine quota) for today's NBA player props
-- (8 markets, plain + participation-protected), stores the current state in novig_markets and a change-only history in
-- novig_quotes (every row re-stored in the final 30 min = is_closing). Then it prices every quote with our v2 fair
-- (ops.bet_nba_fair, the My Bets math: sportsbook consensus moved to Novig's strike with the player's simulation, plus
-- the model shift) and logs every side with EV >= 0 after Novig's taker fee in novig_evals (the Phase 1 dataset).
-- Bot: novig_bot_config (one row; env 'shadow' = simulated fills on the real book, nothing sent) + novig_bot_orders;
-- 'paper' also sends orders to Novig's play-money exchange; 'production' = real money, only on the user's go.
-- Graded by public.novig_bot_grade() from player_games (DNP = void: protected markets only).
-- Service role only (RLS on, no policies, anon/authenticated revoked).

-- ---------------------------------------------------------------- markets (current state)
create table if not exists public.novig_markets (
  market_id      text primary key,
  event_id       text not null,
  event_desc     text,
  starts_utc     timestamptz,
  et_date        date not null,
  novig_type     text not null,               -- POINTS, POINTS_PROTECTED, ...
  protected      boolean not null,
  market         text not null,               -- our code: pts reb ast fg3m pra pr pa ra
  strike         double precision not null,
  player_name    text not null,                -- parsed from the market description
  player_key     text,                         -- matched to today's board (null = unmatched)
  game_id        text,
  over_outcome   text,
  under_outcome  text,
  fee_pre        double precision,             -- market.fee.preGame.coefficient (null = no pre-game fee)
  fee_live       double precision,
  status         text,
  over_bid       double precision, over_bid_qty int,
  under_bid      double precision, under_bid_qty int,
  over_last      double precision,
  volume         bigint, open_interest int,
  first_seen     timestamptz not null default now(),
  last_seen      timestamptz not null default now()
);
create index if not exists novig_markets_date on public.novig_markets (et_date, player_key);

-- ---------------------------------------------------------------- quote history (change-only; closing = all)
-- Buy OVER at 1 - under_bid (size under_bid_qty), buy UNDER at 1 - over_bid. Quantities are contracts of 1 cent payout.
create table if not exists public.novig_quotes (
  id             bigint generated always as identity primary key,
  market_id      text not null references public.novig_markets (market_id) on delete cascade,
  fetched_at     timestamptz not null,
  over_bid       double precision, over_bid_qty int,
  under_bid      double precision, under_bid_qty int,
  over_last      double precision,
  volume         bigint, open_interest int,
  status         text,
  is_closing     boolean not null default false
);
create index if not exists novig_quotes_mkt on public.novig_quotes (market_id, fetched_at);

-- ---------------------------------------------------------------- priced sides (EV >= 0 after the taker fee)
create table if not exists public.novig_evals (
  id             bigint generated always as identity primary key,
  run_at         timestamptz not null,
  et_date        date not null,
  market_id      text not null,
  game_id        text, player_key text, market text, strike double precision, protected boolean,
  side           text not null,                -- over | under
  ask            double precision not null,    -- price to buy this side (probability)
  ask_qty        int,                          -- contracts at that price
  fee            double precision,             -- taker fee per contract at the ask (fraction of 1 contract)
  fair           double precision,             -- sportsbook consensus at the strike, P(side | no push)
  model_p        double precision,             -- v2 probability (consensus + model shift), P(side | no push)
  push           double precision,
  n_books        int,
  ev             double precision,             -- model_p / (ask + fee) - 1
  ev_fair        double precision,             -- fair / (ask + fee) - 1
  mins_to_tip    double precision
);
create index if not exists novig_evals_date on public.novig_evals (et_date, market_id, side);

-- ---------------------------------------------------------------- collector runs
create table if not exists public.novig_runs (
  run_at         timestamptz primary key,
  et_date        date not null,
  status         text not null,
  n_markets      int, n_matched int, n_quotes int, n_evals int,
  unmatched      jsonb,
  bot            jsonb,                         -- the bot's summary for this run (skips, orders, guard hits)
  error          text
);

-- ---------------------------------------------------------------- bot config (ONE row)
create table if not exists public.novig_bot_config (
  id                 int primary key default 1 check (id = 1),
  enabled            boolean not null default true,    -- kill switch: false = evaluate + log only, no bot step at all
  env                text not null default 'shadow' check (env in ('shadow', 'paper', 'production')),
                     -- shadow = decide on the REAL Novig book, simulate the fill from its depth, send nothing (the test);
                     -- paper = also send the order to Novig's play-money exchange (plumbing test; its book is simulated);
                     -- production = real money: ONLY on the user's go, after shadow beats the close.
  bankroll           double precision not null default 1000,  -- starting bankroll in dollars (paper: $10,000 wallet)
  kelly_frac         double precision not null default 0.25,
  max_stake_pct      double precision not null default 0.01,  -- per bet, of current bankroll
  daily_risk_pct     double precision not null default 0.05,  -- total cost of today's orders
  max_game_pct       double precision not null default 0.02,  -- total cost per game
  max_open_pct       double precision not null default 0.15,  -- cost of all ungraded orders
  min_ev             double precision not null default 0.045, -- after the taker fee, v2 probability
  min_ev_fair        double precision not null default 0.0,   -- the market-only fair must not be negative either
  max_gap            double precision not null default 0.08,  -- skip if fair - (ask + fee) > this (stale / news)
  min_books          int not null default 3,
  min_pplay          double precision not null default 0.9,
  min_price          double precision not null default 0.30,  -- ask band (about +233 .. -300)
  max_price          double precision not null default 0.75,
  min_mins_to_tip    double precision not null default 15,
  protected_only     boolean not null default true,
  max_orders_per_run int not null default 6,
  min_order_dollars  double precision not null default 1,
  updated_at         timestamptz not null default now()
);
insert into public.novig_bot_config (id) values (1) on conflict (id) do nothing;

-- ---------------------------------------------------------------- bot orders
create table if not exists public.novig_bot_orders (
  id             bigint generated always as identity primary key,
  env            text not null,
  created_at     timestamptz not null default now(),
  et_date        date not null,
  game_id        text not null, tip_utc timestamptz,
  player_key     text not null, player_name text,
  market         text not null, side text not null, strike double precision not null,
  market_id      text not null, outcome_id text not null, protected boolean,
  decision       jsonb not null,               -- ask, ask_qty, fee, fair, model_p, ev, kelly, stake, bankroll ...
  limit_price    double precision not null,
  qty_req        int not null,
  client_id      uuid not null unique,
  order_id       text,
  status         text not null,                -- sim | placed | filled | partial | unfilled | rejected | error
  filled_qty     int not null default 0,
  cost           double precision not null default 0,   -- dollars
  fee            double precision not null default 0,   -- dollars
  raw            jsonb,
  close_ask      double precision,             -- Novig price for this side in its last pre-tip snapshot
  close_fair     double precision,             -- sportsbook consensus at the strike at the close
  clv            double precision,             -- close_fair / avg price paid - 1
  actual         double precision,
  result         text not null default 'open', -- open | won | lost | push | void
  pnl            double precision,
  graded_at      timestamptz
);
create index if not exists novig_bot_orders_date on public.novig_bot_orders (et_date);

-- ---------------------------------------------------------------- fair price for many Novig strikes at once
-- p_items: [{"i": 0, "g": game_id, "p": player_key, "m": market, "l": strike}, ...] (side over; under = 1 - over).
create or replace function public.novig_fair(p_items jsonb, p_close boolean default false)
returns table (i int, fair double precision, push double precision, model_p double precision,
               mkt_line double precision, n_books int)
language plpgsql stable security definer
set search_path = public, ops, pg_catalog
as $$
declare it jsonb; f record;
begin
  for it in select * from jsonb_array_elements(p_items) loop
    select * into f from ops.bet_nba_fair(it->>'g', it->>'p', it->>'m', 'over', (it->>'l')::double precision, p_close);
    if found then
      i := (it->>'i')::int; fair := f.fair; push := f.push; model_p := f.model_p; mkt_line := f.mkt_line; n_books := f.n_books;
      return next;
    end if;
  end loop;
end;
$$;

-- ---------------------------------------------------------------- grading (called by the bot each run)
create or replace function public.novig_bot_grade()
returns int
language plpgsql security definer
set search_path = public, pg_catalog
as $$
declare n int;
begin
  with g as (
    select o.id, o.side, o.strike, o.filled_qty, o.cost, o.fee,
           case when pg.game_id is null then null
                when pg.did_not_play or coalesce(pg.min, 0) = 0 then 'dnp' end as dnp,
           case o.market when 'pts' then pg.pts when 'reb' then pg.oreb + pg.dreb when 'ast' then pg.ast when 'fg3m' then pg.fg3m
                         when 'pra' then pg.pts + pg.oreb + pg.dreb + pg.ast when 'pr' then pg.pts + pg.oreb + pg.dreb
                         when 'pa' then pg.pts + pg.ast when 'ra' then pg.oreb + pg.dreb + pg.ast end::double precision as v,
           exists (select 1 from player_games x where x.game_id = o.game_id) as boxed
    from novig_bot_orders o
    left join player_games pg on pg.game_id = o.game_id
      and ((o.player_key ~ '^[0-9]+$' and pg.nba_player_id = o.player_key::bigint)
           or (o.player_key like 'e:%' and pg.espn_player_id = substr(o.player_key, 3)))
    where o.result = 'open' and o.tip_utc < now()
  ), r as (
    select g.*, case when g.filled_qty = 0 then 'void'
                     when g.dnp is not null or g.v is null then 'void'
                     when g.v = g.strike then 'push'
                     when (g.v > g.strike) = (g.side = 'over') then 'won' else 'lost' end as res
    from g where g.boxed
  ), u as (
    update novig_bot_orders o set actual = r.v, result = r.res, graded_at = now(),
           pnl = case r.res when 'won' then r.filled_qty * 0.01 - r.cost - r.fee
                            when 'lost' then -r.cost - r.fee else 0 end
    from r where r.id = o.id
    returning 1)
  select count(*) into n from u;
  return n;
end;
$$;

-- ---------------------------------------------------------------- results view (service role)
create or replace view public.v_novig_bot as
select o.env, o.et_date, count(*) filter (where o.filled_qty > 0) as fills,
       count(*) filter (where o.result = 'won') as won, count(*) filter (where o.result = 'lost') as lost,
       count(*) filter (where o.result in ('push', 'void') and o.filled_qty > 0) as void_push,
       round(sum(o.cost)::numeric, 2) as staked, round(sum(o.fee)::numeric, 2) as fees,
       round(sum(o.pnl)::numeric, 2) as pnl,
       round((sum(o.pnl) / nullif(sum(o.cost + o.fee) filter (where o.result in ('won', 'lost')), 0) * 100)::numeric, 1) as roi_pct,
       round((avg((o.clv > 0)::int) filter (where o.clv is not null) * 100)::numeric, 0) as clv_beat_pct,
       round((avg((o.decision->>'ev')::double precision) filter (where o.filled_qty > 0) * 100)::numeric, 1) as avg_ev_pct
from novig_bot_orders o
group by o.env, o.et_date;

-- ---------------------------------------------------------------- lock down
alter table public.novig_markets    enable row level security;
alter table public.novig_quotes     enable row level security;
alter table public.novig_evals      enable row level security;
alter table public.novig_runs       enable row level security;
alter table public.novig_bot_config enable row level security;
alter table public.novig_bot_orders enable row level security;
revoke all on public.novig_markets, public.novig_quotes, public.novig_evals, public.novig_runs,
              public.novig_bot_config, public.novig_bot_orders, public.v_novig_bot from anon, authenticated;
grant all on public.novig_markets, public.novig_quotes, public.novig_evals, public.novig_runs,
             public.novig_bot_config, public.novig_bot_orders, public.v_novig_bot to service_role;
revoke all on function public.novig_fair(jsonb, boolean) from public, anon, authenticated;
revoke all on function public.novig_bot_grade() from public, anon, authenticated;
grant execute on function public.novig_fair(jsonb, boolean) to service_role;
grant execute on function public.novig_bot_grade() to service_role;
