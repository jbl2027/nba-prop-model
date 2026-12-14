-- 061: paid plans (Stripe) + the paywall (user 2026-11-26). Run in the Supabase SQL editor. Re-runnable.
--
-- Tiers (user): Free = today's top 2 NBA edges + 1 NCAAB value play, the top PrizePicks Optimizer leg, the full graded
-- record / CLV / archive, NBA Player Research, the public calculators, the matchup pages without "Our call".
-- Pro = every edge (NBA + NCAAB), the tracker, the Fair Odds Calculator, the PrizePicks Optimizer's top leg.
-- Sharp = Pro + the PrizePicks Optimizer, Alt 3PM Ladder and Boost Calculator.
--
-- ONE SWITCH: billing_settings.paywall_on (false until launch). While it is off nothing changes for anyone, EXCEPT the
-- accounts in paywall_testers, who get the paid site as if it were live (to test checkout before launch).
-- paywall_tier() = 'free' | 'pro' | 'sharp' for the signed-in caller; everything that isn't a signed-in member request
-- (SQL editor, pg_cron, service role, anon through the token RPCs) = 'sharp' (unrestricted). Admins = 'sharp' unless
-- they are testers.
--
-- Enforced here, in the database (the site only draws the locks):
--   v_edges, prop_edges_grouped   redefined in place (same columns as sql/014): free callers get only the free set
--   v_edge_results_m              = v_edge_results_props, today's rows limited to the free set for free callers
--   v_ncaab_board_m               = v_ncaab_board, today's games limited to the free game for free callers
--   ncaab_game_page(game)         = ncaab_game_detail without "call" (our numbers) for free callers, except the free game
--   alt3pm_ladder_m / alt3pm_tracked_m   Sharp only
--   v_public_props                = v_public_daily_props, today's picks = top 2 once the paywall is on (else 10)
--   locked_preview(date)          what the locks show: game / market / side / EV / books of hidden edges, never the player or line
-- The old names stay readable until launch; sql/062 (launch day) flips the switch and revokes them.
--
-- Stripe -> Supabase without the service key: the site's server calls billing_get / billing_save with BILLING_TOKEN
-- (Cloudflare secret; only its SHA-256 is stored here).
-- Re-run after sql/014 (recreates v_edges / prop_edges_grouped) or sql/015 (drops v_edge_results_m first).

-- ---------------------------------------------------------------- tables
create table if not exists public.billing_settings (
  id          int primary key default 1 check (id = 1),
  paywall_on  boolean not null default false,
  updated_at  timestamptz not null default now()
);
insert into public.billing_settings (id) values (1) on conflict do nothing;

create table if not exists public.paywall_testers (
  user_id   uuid primary key references auth.users (id) on delete cascade,
  added_at  timestamptz not null default now()
);

create table if not exists public.subscriptions (
  user_id                 uuid primary key references auth.users (id) on delete cascade,
  stripe_customer_id      text,
  stripe_subscription_id  text,
  status                  text,          -- Stripe: trialing | active | past_due | canceled | unpaid | incomplete ...
  tier                    text check (tier in ('pro', 'sharp')),
  price_key               text,          -- pro_monthly | pro_yearly | sharp_monthly | sharp_yearly
  livemode                boolean,
  trial_end               timestamptz,
  current_period_end      timestamptz,
  cancel_at_period_end    boolean not null default false,
  card_fingerprint        text,          -- one free trial per card
  had_trial               boolean not null default false,
  updated_at              timestamptz not null default now()
);
create index if not exists subscriptions_customer on public.subscriptions (stripe_customer_id);
create index if not exists subscriptions_fingerprint on public.subscriptions (card_fingerprint);

alter table public.billing_settings enable row level security;
alter table public.paywall_testers enable row level security;
alter table public.subscriptions enable row level security;
revoke all on public.billing_settings, public.paywall_testers, public.subscriptions from public, anon, authenticated;

-- Testers = the admins (you), so the paid site can be tried before launch. Remove: delete from paywall_testers;
insert into public.paywall_testers (user_id)
select user_id from public.user_roles where role = 'admin'
on conflict do nothing;

-- ---------------------------------------------------------------- who gets what
create or replace function public.paywall_active()
returns boolean
language sql stable security definer
set search_path = public, pg_catalog
as $$
  select coalesce((select paywall_on from billing_settings where id = 1), false)
      or exists (select 1 from paywall_testers where user_id = auth.uid())
$$;

create or replace function public.paywall_tier()
returns text
language plpgsql stable security definer
set search_path = public, pg_catalog
as $$
declare
  claims jsonb := nullif(current_setting('request.jwt.claims', true), '')::jsonb;
  uid    uuid;
  t      text;
begin
  if claims is null or coalesce(claims ->> 'role', '') <> 'authenticated' then
    return 'sharp';                                  -- SQL editor, cron, service role, token RPCs
  end if;
  uid := (claims ->> 'sub')::uuid;
  if not paywall_active() then
    return 'sharp';                                  -- before launch: everything stays open
  end if;
  if not exists (select 1 from paywall_testers where user_id = uid) and has_role(uid, 'admin') then
    return 'sharp';
  end if;
  select s.tier into t from subscriptions s
  where s.user_id = uid and s.status in ('trialing', 'active')   -- past_due = free until paid (sql/080)
    and coalesce(s.current_period_end, now()) > now() - interval '3 days';
  return coalesce(t, 'free');
end;
$$;

-- Today's free NBA set: the public page's top 2 (same picks, so the board and /props agree) + the top PrizePicks leg
-- (the optimizer's free preview).
create or replace function public.free_edge_keys(p_date date)
returns table (game_id text, player_key text, market text)
language sql stable security definer
set search_path = public, pg_catalog
as $$
  select e.game_id::text, e.player_key::text, e.market::text
  from store_edges_grouped e
  join v_public_daily_props p on p.game_id = e.game_id and p.player_name = e.player_name and p.market = e.market
  where e.game_date = p_date and p.game_date = p_date and p.rank <= 2
  union
  select * from (
    select e.game_id::text, e.player_key::text, e.market::text
    from store_edges e
    where e.game_date = p_date and e.book = 'prizepicks' and e.edge_rule = 'v2' and not coalesce(e.suspended, false)
      and e.tip_utc > now() and e.model_side is not null and e.model_p_over is not null
    order by case when e.model_side = 'over' then e.model_p_over
                  else coalesce(e.model_p_under, 1 - e.model_p_over - coalesce(e.model_p_push, 0)) end
             / greatest(1 - coalesce(e.model_p_push, 0), 1e-9) desc
    limit 1
  ) pp
$$;

-- Today's free NCAAB game: the top expected-return spread / total paper play logged at 10 AM (fixed for the day);
-- before that, the board's best current value play.
create or replace function public.free_ncaab_game(p_date date)
returns text
language sql stable security definer
set search_path = public, pg_catalog
as $$
  select coalesce(
    (select b.game_id::text from ncaab_paper_bets b
     where b.game_date = p_date and b.rule = 'model' and b.market in ('spread', 'total')
     order by b.ev desc nulls last, b.game_id limit 1),
    (select v.game_id::text from v_ncaab_board v
     where v.game_date = p_date and (v.spread_value is not null or v.total_value is not null)
     order by greatest(case when v.spread_value is not null then v.spread_ev end,
                       case when v.total_value is not null then v.total_ev end) desc nulls last, v.game_id limit 1))
$$;

revoke all on function public.paywall_active(), public.paywall_tier(), public.free_edge_keys(date),
                       public.free_ncaab_game(date) from public;
grant execute on function public.paywall_active() to anon, authenticated, service_role;   -- v_public_props
grant execute on function public.paywall_tier(), public.free_edge_keys(date), public.free_ncaab_game(date)
  to authenticated, service_role;

-- ---------------------------------------------------------------- gated views
-- (Functions in a view run with the caller's EXECUTE rights: the grants above are needed.)
create or replace view v_edges as
select * from store_edges
where game_date = (now() at time zone 'America/New_York')::date
  and ((select public.paywall_tier()) <> 'free'
       or (game_id::text, player_key::text, market::text) in
          (select f.game_id, f.player_key, f.market from public.free_edge_keys((now() at time zone 'America/New_York')::date) f));
create or replace view prop_edges_grouped as
select * from store_edges_grouped
where game_date = (now() at time zone 'America/New_York')::date
  and ((select public.paywall_tier()) <> 'free'
       or (game_id::text, player_key::text, market::text) in
          (select f.game_id, f.player_key, f.market from public.free_edge_keys((now() at time zone 'America/New_York')::date) f));

drop view if exists public.v_edge_results_m;
create view public.v_edge_results_m as
select r.* from v_edge_results_props r
where r.game_date < (now() at time zone 'America/New_York')::date
   or (select public.paywall_tier()) <> 'free'
   or (r.game_id::text, r.player_key::text, r.market::text) in
      (select f.game_id, f.player_key, f.market from public.free_edge_keys((now() at time zone 'America/New_York')::date) f);

drop view if exists public.v_ncaab_board_m;
create view public.v_ncaab_board_m as
select b.* from v_ncaab_board b
where b.game_date < (now() at time zone 'America/New_York')::date
   or (select public.paywall_tier()) <> 'free'
   or b.game_id::text = (select public.free_ncaab_game((now() at time zone 'America/New_York')::date));

drop view if exists public.v_public_props;
create view public.v_public_props as
select p.* from v_public_daily_props p
where p.game_date < (now() at time zone 'America/New_York')::date
   or p.rank <= case when public.paywall_active() then 2 else 10 end;

revoke all on public.v_edge_results_m, public.v_ncaab_board_m, public.v_public_props from public, anon, authenticated;
grant select on public.v_edge_results_m, public.v_ncaab_board_m to authenticated, service_role;
grant select on public.v_public_props to anon, authenticated, service_role;

-- ---------------------------------------------------------------- gated functions
create or replace function public.ncaab_game_page(p_game_id text)
returns jsonb
language plpgsql stable security definer
set search_path = public, pg_catalog
as $$
declare
  d jsonb := ncaab_game_detail(p_game_id);
  today date := (now() at time zone 'America/New_York')::date;
begin
  if d is null or paywall_tier() <> 'free' or p_game_id = free_ncaab_game(today)
     or coalesce((d -> 'game' ->> 'game_date')::date, today) < today then
    return d;
  end if;
  return (d - 'call') || jsonb_build_object('locked', true);   -- the matchup stays; our numbers need Pro
end;
$$;

create or replace function public.alt3pm_ladder_m(p_date date default null)
returns table (game_id text, tip_utc timestamptz, matchup text, team text, player_key text, player_name text,
               rung int, best_book text, best_price int, n_books int, books jsonb, main_line real, main_over numeric,
               p_sim numeric, fair numeric, ev numeric, is_value boolean)
language sql stable security definer
set search_path = public, ops, pg_catalog
as $$ select * from alt3pm_ladder(p_date) where paywall_tier() = 'sharp' $$;

create or replace function public.alt3pm_tracked_m(p_date date)
returns table (game_date date, game_id text, tip_utc timestamptz, matchup text, player_key text, player_name text,
               rung int, book text, kind text, price int, fair numeric, ev numeric, logged_utc timestamptz,
               close_price int, clv_implied numeric, actual int, result text, profit numeric)
language sql stable security definer
set search_path = public, ops, pg_catalog
as $$ select * from alt3pm_tracked(p_date) where paywall_tier() = 'sharp' $$;

-- What the locks show (never the player or the line): free = hidden NBA edges + NCAAB value plays; every tier below
-- Sharp = how many more PrizePicks legs the optimizer has.
create or replace function public.locked_preview(p_date date default null)
returns jsonb
language plpgsql stable security definer
set search_path = public, pg_catalog
as $$
declare
  d    date := coalesce(p_date, (now() at time zone 'America/New_York')::date);
  t    text := paywall_tier();
  nba  jsonb := '[]';
  col  jsonb := '[]';
  pp   int := 0;
begin
  if t = 'free' then
    -- Only real edges (the same screen as the site's board, betting.ts eligibleEdge): flagged, strength 1-4x,
    -- not low confidence, P(play) >= 0.9, one side per player + market. (Without it the count was every priced prop.)
    select coalesce(jsonb_agg(jsonb_build_object('game_id', e.game_id, 'market', e.market, 'stat', e.stat,
                                                 'side', e.model_side, 'ev', round(coalesce(e.rule_ev, e.ev)::numeric, 3),
                                                 'books', e.book_count, 'best_play', coalesce(e.best_play, false),
                                                 'tip_utc', e.tip_utc)
                              order by coalesce(e.best_play, false) desc, coalesce(e.rule_ev, e.ev) desc nulls last), '[]')
    into nba
    from (
      select distinct on (g.game_id, g.player_key, g.market) g.*
      from store_edges_grouped g
      where g.game_date = d and g.tip_utc > now() and not coalesce(g.suspended, false) and g.model_side is not null
        and g.edge_ratio >= 1 and g.edge_ratio <= 4 and (g.edge_rule is distinct from 'v2' or g.flagged)
        and g.confidence is distinct from 'low' and g.p_play >= 0.9
      order by g.game_id, g.player_key, g.market, g.edge_ratio desc
    ) e
    where (e.game_id::text, e.player_key::text, e.market::text) not in (select * from free_edge_keys(d));
    select coalesce(jsonb_agg(x order by (x ->> 'ev')::numeric desc), '[]') into col from (
      select jsonb_build_object('game_id', v.game_id, 'away_id', v.away_id, 'home_id', v.home_id, 'away_name', v.away_name,
                                'home_name', v.home_name, 'market', 'spread', 'ev', v.spread_ev, 'strong', v.spread_ev >= 0.08,
                                'big', abs(v.spread_value_line) >= 20, 'tip_utc', v.tip_utc) as x
      from v_ncaab_board v
      where v.game_date = d and v.spread_value is not null and v.tip_utc > now() and v.game_id::text is distinct from free_ncaab_game(d)
      union all
      select jsonb_build_object('game_id', v.game_id, 'away_id', v.away_id, 'home_id', v.home_id, 'away_name', v.away_name,
                                'home_name', v.home_name, 'market', 'total', 'ev', v.total_ev, 'strong', v.total_ev >= 0.08, 'big', false, 'tip_utc', v.tip_utc)
      from v_ncaab_board v
      where v.game_date = d and v.total_value is not null and v.tip_utc > now() and v.game_id::text is distinct from free_ncaab_game(d)
    ) z;
  end if;
  if t <> 'sharp' then
    select greatest(count(*) - 1, 0) into pp from store_edges e
    where e.game_date = d and e.book = 'prizepicks' and e.edge_rule = 'v2' and not coalesce(e.suspended, false)
      and e.tip_utc > now() and e.model_side is not null and e.model_p_over is not null
      and case when e.model_side = 'over' then e.model_p_over
               else coalesce(e.model_p_under, 1 - e.model_p_over - coalesce(e.model_p_push, 0)) end
          / greatest(1 - coalesce(e.model_p_push, 0), 1e-9) >= 0.55;
  end if;
  return jsonb_build_object('tier', t, 'nba', nba, 'ncaab', col, 'pp_more', pp);
end;
$$;

-- The account's plan for the site (pricing page, account menu, locks).
create or replace function public.my_billing()
returns jsonb
language sql stable security definer
set search_path = public, pg_catalog
as $$
  select jsonb_build_object(
    'tier', paywall_tier(), 'paywall', paywall_active(),
    'status', s.status, 'plan', s.price_key, 'trial_end', s.trial_end, 'renews_at', s.current_period_end,
    'cancel_at_period_end', coalesce(s.cancel_at_period_end, false), 'had_trial', coalesce(s.had_trial, false),
    'has_billing', s.stripe_customer_id is not null)
  from (select 1) one
  left join subscriptions s on s.user_id = auth.uid()
$$;

-- Signed-out pages: show pricing only once the paywall is live.
create or replace function public.paywall_public()
returns boolean
language sql stable security definer
set search_path = public, pg_catalog
as $$ select coalesce((select paywall_on from billing_settings where id = 1), false) $$;

revoke all on function public.ncaab_game_page(text), public.alt3pm_ladder_m(date), public.alt3pm_tracked_m(date),
                       public.locked_preview(date), public.my_billing(), public.paywall_public() from public, anon;
grant execute on function public.ncaab_game_page(text), public.alt3pm_ladder_m(date), public.alt3pm_tracked_m(date),
                          public.locked_preview(date), public.my_billing() to authenticated, service_role;
grant execute on function public.paywall_public() to anon, authenticated, service_role;

-- ---------------------------------------------------------------- Stripe webhook / checkout (site server, BILLING_TOKEN)
create or replace function public.billing_check(p_token text)
returns void
language plpgsql stable
set search_path = public, extensions, pg_catalog
as $$
begin
  if p_token is null
     or encode(extensions.digest(p_token, 'sha256'), 'hex') <> 'a5912b890e3caa9bfc374ab3728325be57e065971ab266995e3ec2bef86a26ec' then
    raise exception 'invalid token';
  end if;
end;
$$;

create or replace function public.billing_get(p_token text, p_user_id uuid)
returns jsonb
language plpgsql stable security definer
set search_path = public, pg_catalog
as $$
declare
  r jsonb;
begin
  perform billing_check(p_token);
  select to_jsonb(s) into r from subscriptions s where s.user_id = p_user_id;
  return coalesce(r, '{}'::jsonb);
end;
$$;

-- p: {customer, subscription, status, tier, price_key, livemode, trial_end, current_period_end, cancel_at_period_end,
--     card_fingerprint} (any subset). Returns {trial_reused}: true when this card already had a trial on another account.
create or replace function public.billing_save(p_token text, p_user_id uuid, p jsonb)
returns jsonb
language plpgsql security definer
set search_path = public, pg_catalog
as $$
declare
  reused boolean;
begin
  perform billing_check(p_token);
  insert into subscriptions (user_id) values (p_user_id) on conflict do nothing;
  update subscriptions set
    stripe_customer_id     = coalesce(p ->> 'customer', stripe_customer_id),
    stripe_subscription_id = coalesce(p ->> 'subscription', stripe_subscription_id),
    status                 = coalesce(p ->> 'status', status),
    tier                   = coalesce(p ->> 'tier', tier),
    price_key              = coalesce(p ->> 'price_key', price_key),
    livemode               = coalesce((p ->> 'livemode')::boolean, livemode),
    trial_end              = case when p ? 'trial_end' then (p ->> 'trial_end')::timestamptz else trial_end end,
    current_period_end     = case when p ? 'current_period_end' then (p ->> 'current_period_end')::timestamptz
                                  else current_period_end end,
    cancel_at_period_end   = coalesce((p ->> 'cancel_at_period_end')::boolean, cancel_at_period_end),
    card_fingerprint       = coalesce(p ->> 'card_fingerprint', card_fingerprint),
    had_trial              = had_trial or coalesce(p ->> 'status', '') = 'trialing',
    updated_at             = now()
  where user_id = p_user_id;
  reused := coalesce(p ->> 'status', '') = 'trialing' and p ->> 'card_fingerprint' is not null
            and exists (select 1 from subscriptions o where o.card_fingerprint = p ->> 'card_fingerprint'
                        and o.user_id <> p_user_id and o.had_trial);
  return jsonb_build_object('trial_reused', reused);
end;
$$;

revoke all on function public.billing_check(text), public.billing_get(text, uuid), public.billing_save(text, uuid, jsonb)
  from public, anon, authenticated;
grant execute on function public.billing_get(text, uuid), public.billing_save(text, uuid, jsonb) to anon, service_role;

-- Checks:
--   select paywall_tier(), paywall_active();                      -- SQL editor: 'sharp', false
--   select * from paywall_testers;                                -- your admin account
--   select game_id, player_key, market from free_edge_keys(current_date);
--   select free_ncaab_game(current_date);
