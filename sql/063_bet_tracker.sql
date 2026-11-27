-- 063: My Bets — members' own bet + CLV tracker (2026-11-27, user). Run in the Supabase SQL editor after sql/061.
-- Re-runnable.
--
-- Each member logs their own bets (from any page's "+ Track" button or the tracker page). Private: RLS, a member
-- reads only their own rows; writes go through the RPCs below, which price every leg on the server so EV / CLV use
-- the same math as the model (no client-sent probabilities).
--
-- Per leg (NBA props: pts reb ast fg3m pra pr pa ra; NCAAB: spread total ml):
--   fair_log   = market fair P(our side | no push) at the bettor's line when logged
--   fair_close = the same at tip (last closing snapshot)
--   NBA fair at ANY line = sql/042's v2 fair: the sportsbook consensus (no-vig, not PrizePicks / Underdog / Fliff)
--                moved to this line with the player's simulated distribution (so 30.5 vs a 27.5 close counts as
--                probability, sized by the player's own spread; integer lines: push mass removed).
--                No distribution: books posting exactly this line only.
--   NCAAB fair = each book's no-vig price turned into a market margin / total on a normal curve (sd from
--                ncaab_rule_config: spread 11.3, total 16.7), averaged, then read off at the bettor's number; ML = no-vig.
--   model_p    = NBA only: sql/042's edge-tier probability (consensus + c_fit x shrink x centered sim gap).
-- Per bet: ev_market / ev_model at log = (1 - push) x (P x decimal - 1) at the bettor's price (boost applied);
--   clv = the same with fair_close (EV vs the close, a %: line moves and price moves in one number).
--   Parlays (kind 'parlay'): legs multiply (independent; voided / pushed legs drop out), price = the bet's odds.
--   Bets logged after tip get no CLV (late = true).
-- Grading (pg_cron every 15 min, ops.user_bets_tick): NBA from player_games (box score; did not play = void),
--   NCAAB from ncaab_games finals. sport 'other' = manual (settle_bet).
-- Logging requires paywall_tier() = 'sharp' (everyone before launch; Sharp after). Reading your own history never does.

-- ---------------------------------------------------------------- tables
create table if not exists public.user_bets (
  id           uuid primary key default gen_random_uuid(),
  user_id      uuid not null references auth.users (id) on delete cascade,
  created_at   timestamptz not null default now(),
  kind         text not null default 'single' check (kind in ('single', 'parlay')),
  source       text,                         -- edges | ncaab | tracker | tools | boost | prizepicks | player | other
  book         text,
  stake        numeric not null check (stake > 0 and stake <= 1000),   -- units
  unit_usd     numeric check (unit_usd is null or unit_usd > 0),       -- the member's unit size when logged
  odds         int not null check (odds <= -100 or odds >= 100),       -- American; parlays: the book's parlay price
  boost_pct    numeric check (boost_pct is null or (boost_pct > 0 and boost_pct <= 500)),
  notes        text check (length(notes) <= 500),
  edited       boolean not null default false, -- line or odds typed over what the page showed
  late         boolean not null default false, -- logged after the first leg tipped: no CLV
  ev_market    double precision,
  ev_model     double precision,
  clv          double precision,
  status       text not null default 'open' check (status in ('open', 'won', 'lost', 'push', 'void')),
  result_units double precision,
  settled_at   timestamptz,
  manual       boolean not null default false
);
create index if not exists user_bets_user on public.user_bets (user_id, created_at desc);
create index if not exists user_bets_open on public.user_bets (status) where status = 'open';

create table if not exists public.user_bet_legs (
  id           uuid primary key default gen_random_uuid(),
  bet_id       uuid not null references public.user_bets (id) on delete cascade,
  user_id      uuid not null references auth.users (id) on delete cascade,
  leg_no       int not null,
  sport        text not null check (sport in ('nba', 'ncaab', 'other')),
  game_id      text,
  game_date    date,
  tip_utc      timestamptz,
  matchup      text,
  player_key   text,
  player_name  text,
  market       text,                         -- nba: pts ...; ncaab: spread | total | ml; other: free text
  side         text check (side in ('over', 'under', 'home', 'away')),
  line         double precision,             -- the bettor's number (spread from the bet side: away +3.5 = 3.5)
  odds         int check (odds is null or odds <= -100 or odds >= 100),
  label        text check (length(label) <= 200),
  fair_log     double precision,
  push_log     double precision,
  model_p      double precision,
  fair_close   double precision,
  push_close   double precision,
  close_line   double precision,             -- the market's main line at close (NBA: most common; NCAAB: average)
  clv_done     boolean not null default false,
  actual       double precision,             -- stat / margin / total used to grade
  result       text not null default 'open' check (result in ('open', 'won', 'lost', 'push', 'void')),
  unique (bet_id, leg_no)
);
create index if not exists user_bet_legs_bet on public.user_bet_legs (bet_id);
create index if not exists user_bet_legs_open on public.user_bet_legs (game_id) where result = 'open';

alter table public.user_bets enable row level security;
alter table public.user_bet_legs enable row level security;
revoke all on public.user_bets, public.user_bet_legs from public, anon, authenticated;
grant select on public.user_bets, public.user_bet_legs to authenticated;
drop policy if exists user_bets_own on public.user_bets;
create policy user_bets_own on public.user_bets for select to authenticated using (user_id = auth.uid());
drop policy if exists user_bet_legs_own on public.user_bet_legs;
create policy user_bet_legs_own on public.user_bet_legs for select to authenticated using (user_id = auth.uid());

-- ---------------------------------------------------------------- price helpers
create or replace function ops.am_dec(p int) returns double precision language sql immutable as $$
  select case when p is null then null when p < 0 then 1 + 100.0 / (-p) else 1 + p / 100.0 end
$$;

-- inverse standard normal CDF (Acklam, |rel error| < 1.2e-9)
create or replace function ops.nprobit(p double precision) returns double precision language plpgsql immutable as $$
declare
  a double precision[] := array[-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00];
  b double precision[] := array[-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01];
  c double precision[] := array[-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00];
  d double precision[] := array[7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00];
  q double precision; r double precision; pl double precision := 0.02425;
begin
  if p is null or p <= 0 or p >= 1 then return null; end if;
  if p < pl then
    q := sqrt(-2 * ln(p));
    return (((((c[1]*q+c[2])*q+c[3])*q+c[4])*q+c[5])*q+c[6]) / ((((d[1]*q+d[2])*q+d[3])*q+d[4])*q+1);
  elsif p > 1 - pl then
    q := sqrt(-2 * ln(1 - p));
    return -(((((c[1]*q+c[2])*q+c[3])*q+c[4])*q+c[5])*q+c[6]) / ((((d[1]*q+d[2])*q+d[3])*q+d[4])*q+1);
  end if;
  q := p - 0.5; r := q * q;
  return (((((a[1]*r+a[2])*r+a[3])*r+a[4])*r+a[5])*r+a[6])*q / (((((b[1]*r+b[2])*r+b[3])*r+b[4])*r+b[5])*r+1);
end;
$$;

-- P(X >= k) from a stored survival window (sql/008)
create or replace function ops.sf_at(sf smallint[], lo smallint[], n smallint[], off smallint[], si int, k int)
returns double precision language sql immutable as $$
  select case when k < lo[si] then 1.0 when k >= lo[si] + n[si] then 0.0 else sf[off[si] + k - lo[si] + 1] / 10000.0 end
$$;

-- ---------------------------------------------------------------- NBA prop fair price at any line
-- p_close = false: the latest line per sportsbook now; true: each book's last closing-snapshot row before tip.
-- Returns P(side | no push), the push chance, the model probability, the market's main line, and the book count.
create or replace function ops.bet_nba_fair(p_game text, p_player text, p_market text, p_side text, p_line double precision,
                                            p_close boolean)
returns table (fair double precision, push double precision, model_p double precision, mkt_line double precision, n_books int)
language plpgsql stable security definer
set search_path = public, ops, pg_catalog
as $$
declare
  si   int := case p_market when 'pts' then 2 when 'reb' then 3 when 'ast' then 4 when 'fg3m' then 5 when 'pra' then 9
                            when 'pr' then 10 when 'pa' then 11 when 'ra' then 12 end;
  tip  timestamptz;
  dd   projection_dists%rowtype;
  has  boolean := false;
  k    int; s_o double precision; s_l double precision; pu double precision := 0; sc double precision;
  adj  double precision; f double precision; m double precision; nb int; ml double precision;
  cf   double precision; sh double precision; ctr double precision;
begin
  if si is null or p_line is null or p_side not in ('over', 'under') then return; end if;
  select g.tip_utc into tip from games g where g.game_id = p_game;
  select pd.* into dd
  from projections p join projection_dists pd on pd.run_id = p.run_id and pd.game_id = p.game_id and pd.player_key = p.player_key
  where p.game_id = p_game and p.player_key = p_player and p.run_kind = 'live'
    and p.asof_utc < coalesce(tip, now()) and p.asof_utc <= now()
  order by p.asof_utc desc limit 1;
  has := found;

  if has then
    k := floor(p_line)::int + 1;
    s_o := ops.sf_at(dd.sf, dd.sf_lo, dd.sf_n, dd.sf_off, si, k);
    s_l := ops.sf_at(dd.sf, dd.sf_lo, dd.sf_n, dd.sf_off, si, k - 1);
    pu := case when p_line = floor(p_line) then greatest(s_l - s_o, 0) else 0 end;
    sc := case when pu >= 1 then null else least(greatest(s_o / (1 - pu), 0.02), 0.98) end;
  end if;

  with lns as (
    select distinct on (l.book) l.book, l.line::double precision as line, l.suspended,
           public.nv_side(l.over_price, l.under_price, 'over') as nvo
    from prop_lines l
    where l.game_id = p_game and l.player_key = p_player and l.market = p_market
      and l.book not in ('prizepicks', 'underdog', 'fliff')
      and l.fetched_at < coalesce(tip, now() + interval '1 day') and l.fetched_at <= now()
      and (not p_close or l.is_closing)
    order by l.book, l.fetched_at desc
  ), ok as (
    select ln.*, l2.pu2,
           case when has then least(greatest(ops.sf_at(dd.sf, dd.sf_lo, dd.sf_n, dd.sf_off, si, floor(ln.line)::int + 1)
                                             / nullif(1 - l2.pu2, 0), 0.02), 0.98) end as sc_b
    from lns ln
    cross join lateral (select case when has and ln.line = floor(ln.line)
                                    then greatest(ops.sf_at(dd.sf, dd.sf_lo, dd.sf_n, dd.sf_off, si, floor(ln.line)::int)
                                                - ops.sf_at(dd.sf, dd.sf_lo, dd.sf_n, dd.sf_off, si, floor(ln.line)::int + 1), 0)
                                    else 0 end as pu2) l2
    where ln.nvo is not null and not ln.suspended
  )
  select avg(ok.nvo - ok.sc_b), count(*)::int,
         avg(ok.nvo) filter (where ok.line = p_line),
         mode() within group (order by ok.line)
  into adj, nb, m, ml
  from ok;

  if has and sc is not null and adj is not null then
    f := least(greatest(sc + adj, 0.02), 0.98);
  elsif m is not null then
    f := m;                                           -- no distribution: books at exactly this line
  end if;
  if f is null then return query select null::double precision, null::double precision, null::double precision, ml, coalesce(nb, 0); return; end if;

  if has and sc is not null then
    select r.c_fit, r.edge_shrink into cf, sh from edge_rule_config r where r.id = 1;
    select z.center into ctr from edge_rule_centers z where z.market = p_market;
    if cf is not null then
      m := 1.0 / (1.0 + exp(-(ln(f / (1 - f)) + cf * sh * (ln(sc / (1 - sc)) - ln(f / (1 - f)) - coalesce(ctr, 0)))));
    else m := null; end if;
  else m := null; end if;

  return query select case when p_side = 'over' then f else 1 - f end, pu,
                      case when m is null then null when p_side = 'over' then m else 1 - m end, ml, nb;
end;
$$;

-- ---------------------------------------------------------------- NCAAB fair price at any number
-- p_line: the bettor's number from their side (home -3.5 = -3.5, away +3.5 = 3.5; totals = the total; ml = null).
create or replace function ops.bet_ncaab_fair(p_game text, p_market text, p_side text, p_line double precision, p_close boolean)
returns table (fair double precision, mkt_line double precision, n_books int)
language plpgsql stable security definer
set search_path = public, ops, pg_catalog
as $$
declare
  d   date; sd double precision; mu double precision; nb int; ml double precision; f double precision;
begin
  select g.game_date into d from ncaab_games g where g.game_id = p_game;
  if d is null or p_market not in ('spread', 'total', 'ml') then return; end if;
  select coalesce(c.sd, case when p_market = 'total' then 16.693 else 11.323 end) into sd
  from (select 1) one left join ncaab_rule_config c on c.market = case when p_market = 'total' then 'total' else 'spread' end;

  with l as (
    select x.line, public.nv_side(x.ph::numeric, x.pa::numeric, 'over') as nva   -- home (spread / ml) or over (total)
    from ops.ncaab_lines_at(d, now(), case when p_close then 'close' else 'at' end::text) x
    where x.game_id = p_game and x.market = p_market and x.ph is not null and x.pa is not null
  )
  select case when p_market = 'ml' then avg(l.nva)
              when p_market = 'spread' then avg(sd * ops.nprobit(l.nva) - l.line)        -- market home margin
              else avg(l.line + sd * ops.nprobit(l.nva)) end,                           -- market total
         count(*)::int, avg(l.line)
  into mu, nb, ml
  from l where l.nva > 0 and l.nva < 1;
  if mu is null then return query select null::double precision, ml, coalesce(nb, 0); return; end if;

  f := case
    when p_market = 'ml' then case when p_side = 'home' then mu else 1 - mu end
    when p_line is null then null
    when p_market = 'spread' and p_side = 'home' then ops.ncdf((mu + p_line) / sd)
    when p_market = 'spread' then ops.ncdf((p_line - mu) / sd)
    when p_side = 'over' then ops.ncdf((mu - p_line) / sd)
    else ops.ncdf((p_line - mu) / sd) end;
  return query select f, ml, nb;
end;
$$;

-- EV of a bet from its legs (independent legs; voided / pushed legs drop out), at the bet's price.
create or replace function ops.bet_ev(p_bet uuid, p_close boolean) returns double precision
language sql stable security definer set search_path = public, ops, pg_catalog as $$
  select case when count(*) filter (where (case when p_close then l.fair_close else l.fair_log end) is null
                                     and l.result not in ('void', 'push')) > 0 then null
              when bool_and(l.result in ('void', 'push')) then null
              else exp(sum(ln(coalesce(1 - case when p_close then l.push_close else l.push_log end, 1)))
                         filter (where l.result not in ('void', 'push')))
                   * (exp(sum(ln(greatest(case when p_close then l.fair_close else l.fair_log end, 1e-9)))
                            filter (where l.result not in ('void', 'push')))
                      * (1 + (ops.am_dec(b.odds) - 1) * (1 + coalesce(b.boost_pct, 0) / 100.0)) - 1) end
  from user_bets b join user_bet_legs l on l.bet_id = b.id
  where b.id = p_bet
  group by b.odds, b.boost_pct
$$;

-- ---------------------------------------------------------------- logging
-- p = {kind, source, book, stake, unit_usd, odds, boost_pct, notes, edited,
--      legs: [{sport, game_id, player_key, player_name, market, side, line, odds, label}]}
create or replace function public.log_bet(p jsonb)
returns jsonb
language plpgsql volatile security definer
set search_path = public, ops, pg_catalog
as $$
declare
  uid  uuid := auth.uid();
  bid  uuid;
  lg   jsonb;
  i    int := 0;
  n    int := jsonb_array_length(coalesce(p -> 'legs', '[]'));
  v_kind text := coalesce(p ->> 'kind', 'single');
  sp   text; gid text; gd date; tip timestamptz; mu text; mk text; sd text; ln_ double precision;
  v_odds int; r record; v_late boolean := false;
begin
  if uid is null then raise exception 'sign in to track bets'; end if;
  if paywall_tier() <> 'sharp' then raise exception 'My Bets is a Sharp feature'; end if;
  if n < 1 or n > 12 or (v_kind = 'single' and n <> 1) then raise exception 'a bet needs 1 leg (parlays 2-12)'; end if;
  if v_kind = 'parlay' and n < 2 then raise exception 'a parlay needs 2+ legs'; end if;
  if (select count(*) from user_bets where user_id = uid and created_at > now() - interval '1 day') >= 300 then
    raise exception 'daily limit reached'; end if;
  v_odds := coalesce((p ->> 'odds')::int, (p -> 'legs' -> 0 ->> 'odds')::int);
  if v_odds is null then raise exception 'odds required'; end if;

  insert into user_bets (user_id, kind, source, book, stake, unit_usd, odds, boost_pct, notes, edited)
  values (uid, v_kind, left(p ->> 'source', 30), left(p ->> 'book', 40), (p ->> 'stake')::numeric,
          nullif(p ->> 'unit_usd', '')::numeric, v_odds, nullif(p ->> 'boost_pct', '')::numeric,
          nullif(left(p ->> 'notes', 500), ''), coalesce((p ->> 'edited')::boolean, false))
  returning id into bid;

  for lg in select * from jsonb_array_elements(p -> 'legs') loop
    i := i + 1;
    sp := coalesce(lg ->> 'sport', 'other'); gid := lg ->> 'game_id'; mk := lg ->> 'market'; sd := lg ->> 'side';
    ln_ := nullif(lg ->> 'line', '')::double precision;
    gd := null; tip := null; mu := null;
    if sp = 'nba' then
      if mk not in ('pts', 'reb', 'ast', 'fg3m', 'pra', 'pr', 'pa', 'ra', 'stl', 'blk', 'tov') or sd not in ('over', 'under')
         or ln_ is null or lg ->> 'player_key' is null then raise exception 'NBA leg needs player, market, side, line'; end if;
      select g.game_date, g.tip_utc, g.away || ' @ ' || g.home into gd, tip, mu from games g where g.game_id = gid;
      if gd is null then raise exception 'unknown NBA game'; end if;
    elsif sp = 'ncaab' then
      if mk not in ('spread', 'total', 'ml') or (mk = 'total' and sd not in ('over', 'under'))
         or (mk <> 'total' and sd not in ('home', 'away')) or (mk <> 'ml' and ln_ is null) then
        raise exception 'college leg needs market, side, line'; end if;
      select g.game_date, g.tip_utc, coalesce(ta.location, ta.display_name, g.away_id) || ' @ ' || coalesce(th.location, th.display_name, g.home_id)
      into gd, tip, mu
      from ncaab_games g left join ncaab_teams ta on ta.espn_team_id = g.away_id left join ncaab_teams th on th.espn_team_id = g.home_id
      where g.game_id = gid;
      if gd is null then raise exception 'unknown college game'; end if;
    else
      sp := 'other';
      if coalesce(lg ->> 'label', '') = '' then raise exception 'describe the bet'; end if;
    end if;
    if tip is not null and tip <= now() then v_late := true; end if;

    insert into user_bet_legs (bet_id, user_id, leg_no, sport, game_id, game_date, tip_utc, matchup, player_key, player_name,
                               market, side, line, odds, label)
    values (bid, uid, i, sp, case when sp = 'other' then null else gid end, coalesce(gd, nullif(lg ->> 'game_date', '')::date),
            tip, coalesce(mu, left(lg ->> 'matchup', 80)), case when sp = 'nba' then lg ->> 'player_key' end,
            left(lg ->> 'player_name', 80), left(mk, 40), sd, ln_, nullif(lg ->> 'odds', '')::int, left(lg ->> 'label', 200));
  end loop;

  update user_bets set late = v_late where id = bid;
  perform ops.bet_price_legs(bid, false);
  update user_bets b set ev_market = ops.bet_ev(bid, false),
         ev_model = (select case when bool_and(l.model_p is not null) then
                       exp(sum(ln(1 - coalesce(l.push_log, 0)))) * (exp(sum(ln(greatest(l.model_p, 1e-9))))
                         * (1 + (ops.am_dec(b.odds) - 1) * (1 + coalesce(b.boost_pct, 0) / 100.0)) - 1) end
                     from user_bet_legs l where l.bet_id = bid)
  where b.id = bid;

  select b.id, b.ev_market, b.ev_model, b.late into r from user_bets b where b.id = bid;
  return jsonb_build_object('id', r.id, 'ev_market', r.ev_market, 'ev_model', r.ev_model, 'late', r.late);
end;
$$;

-- Price (log time) or close (tip) every leg of a bet.
create or replace function ops.bet_price_legs(p_bet uuid, p_close boolean) returns void
language plpgsql volatile security definer set search_path = public, ops, pg_catalog as $$
declare l record; f record;
begin
  for l in select * from user_bet_legs where bet_id = p_bet and sport in ('nba', 'ncaab') loop
    if l.sport = 'nba' then
      select * into f from ops.bet_nba_fair(l.game_id, l.player_key, l.market, l.side, l.line, p_close);
      if p_close then
        update user_bet_legs set fair_close = f.fair, push_close = f.push, close_line = f.mkt_line, clv_done = true where id = l.id;
      else
        update user_bet_legs set fair_log = f.fair, push_log = f.push, model_p = f.model_p where id = l.id;
      end if;
    else
      select * into f from ops.bet_ncaab_fair(l.game_id, l.market, l.side, l.line, p_close);
      if p_close then
        update user_bet_legs set fair_close = f.fair, push_close = 0, close_line = f.mkt_line, clv_done = true where id = l.id;
      else
        update user_bet_legs set fair_log = f.fair, push_log = 0 where id = l.id;
      end if;
    end if;
  end loop;
  if p_close then update user_bet_legs set clv_done = true where bet_id = p_bet; end if;
end;
$$;

create or replace function public.delete_bet(p_id uuid) returns void
language sql volatile security definer set search_path = public, pg_catalog as $$
  delete from user_bets where id = p_id and user_id = auth.uid()
$$;

-- Stake / notes any time; odds / line only before the first tip (re-priced at the new number).
create or replace function public.update_bet(p_id uuid, p jsonb) returns void
language plpgsql volatile security definer set search_path = public, ops, pg_catalog as $$
declare b user_bets%rowtype; t timestamptz;
begin
  select * into b from user_bets where id = p_id and user_id = auth.uid();
  if not found then raise exception 'bet not found'; end if;
  update user_bets set stake = coalesce((p ->> 'stake')::numeric, stake), notes = coalesce(p ->> 'notes', notes),
                       book = coalesce(p ->> 'book', book) where id = p_id;
  select min(tip_utc) into t from user_bet_legs where bet_id = p_id;
  if (p ? 'odds' or p ? 'line' or p ? 'boost_pct') and b.status = 'open' and (t is null or t > now()) then
    update user_bets set odds = coalesce((p ->> 'odds')::int, odds), boost_pct = case when p ? 'boost_pct' then nullif(p ->> 'boost_pct', '')::numeric else boost_pct end,
                         edited = true where id = p_id;
    if b.kind = 'single' then
      update user_bet_legs set odds = coalesce((p ->> 'odds')::int, odds), line = coalesce((p ->> 'line')::double precision, line)
      where bet_id = p_id;
    end if;
    perform ops.bet_price_legs(p_id, false);
    update user_bets set ev_market = ops.bet_ev(p_id, false) where id = p_id;
  end if;
  if b.status <> 'open' then perform ops.bet_settle(p_id); end if;
end;
$$;

-- Manual result: sport 'other' bets, or any bet the grader can't settle (e.g. postponed).
create or replace function public.settle_bet(p_id uuid, p_status text) returns void
language plpgsql volatile security definer set search_path = public, ops, pg_catalog as $$
begin
  if p_status not in ('open', 'won', 'lost', 'push', 'void') then raise exception 'bad status'; end if;
  if not exists (select 1 from user_bets where id = p_id and user_id = auth.uid()) then raise exception 'bet not found'; end if;
  update user_bet_legs set result = p_status where bet_id = p_id;
  update user_bets set manual = (p_status <> 'open') where id = p_id;
  perform ops.bet_settle(p_id);
end;
$$;

-- ---------------------------------------------------------------- grading
-- A bet's status / units from its legs (parlays: any loss = lost; all void / push = push; else won at the reduced price).
create or replace function ops.bet_settle(p_bet uuid) returns void
language plpgsql volatile security definer set search_path = public, ops, pg_catalog as $$
declare b user_bets%rowtype; st text; dec double precision; d2 double precision; n_live int;
begin
  select * into b from user_bets where id = p_bet;
  select case when bool_or(result = 'lost') then 'lost' when bool_or(result = 'open') then 'open'
              when bool_and(result = 'void') then 'void' when bool_and(result in ('void', 'push')) then 'push'
              else 'won' end,
         count(*) filter (where result = 'won')
  into st, n_live from user_bet_legs where bet_id = p_bet;
  dec := ops.am_dec(b.odds);
  if b.kind = 'parlay' and st = 'won' and exists (select 1 from user_bet_legs where bet_id = p_bet and result in ('void', 'push')) then
    -- reduced parlay: the winning legs' own prices (when given), else the full price scaled by the dropped legs' prices
    select case when bool_and(odds is not null) then exp(sum(ln(ops.am_dec(odds)))) end
    into d2 from user_bet_legs where bet_id = p_bet and result = 'won';
    dec := coalesce(d2, dec);
  end if;
  dec := 1 + (dec - 1) * (1 + coalesce(b.boost_pct, 0) / 100.0);
  update user_bets set status = st,
         result_units = case st when 'won' then b.stake * (dec - 1) when 'lost' then -b.stake when 'open' then null else 0 end,
         settled_at = case when st = 'open' then null else coalesce(settled_at, now()) end
  where id = p_bet;
end;
$$;

create or replace function ops.user_bets_tick() returns text
language plpgsql volatile security definer set search_path = public, ops, pg_catalog as $$
declare r record; n_clv int := 0; n_leg int := 0; n_bet int := 0;
begin
  -- CLV: once every leg has tipped (closing snapshots are written in the final 30 min)
  for r in select b.id from user_bets b
           where not b.late and b.clv is null and b.created_at > now() - interval '3 days'
             and exists (select 1 from user_bet_legs l where l.bet_id = b.id and l.sport in ('nba', 'ncaab'))
             and not exists (select 1 from user_bet_legs l where l.bet_id = b.id and (l.tip_utc is null or l.tip_utc > now())
                             and l.sport in ('nba', 'ncaab'))
             and exists (select 1 from user_bet_legs l where l.bet_id = b.id and not l.clv_done)
  loop
    perform ops.bet_price_legs(r.id, true);
    update user_bets set clv = ops.bet_ev(r.id, true) where id = r.id;
    n_clv := n_clv + 1;
  end loop;

  -- NBA legs: the box score is in (overnight ingest)
  with g as (
    select l.id, l.side, l.line,
           case when pg.game_id is null then null
                when pg.did_not_play or coalesce(pg.min, 0) = 0 then 'dnp' end as dnp,
           case l.market when 'pts' then pg.pts when 'reb' then pg.oreb + pg.dreb when 'ast' then pg.ast when 'fg3m' then pg.fg3m
                         when 'stl' then pg.stl when 'blk' then pg.blk when 'tov' then pg.tov
                         when 'pra' then pg.pts + pg.oreb + pg.dreb + pg.ast when 'pr' then pg.pts + pg.oreb + pg.dreb
                         when 'pa' then pg.pts + pg.ast when 'ra' then pg.oreb + pg.dreb + pg.ast end::double precision as v,
           exists (select 1 from player_games x where x.game_id = l.game_id) as boxed
    from user_bet_legs l
    left join player_games pg on pg.game_id = l.game_id
      and ((l.player_key ~ '^[0-9]+$' and pg.nba_player_id = l.player_key::bigint)
           or (l.player_key like 'e:%' and pg.espn_player_id = substr(l.player_key, 3)))
    where l.sport = 'nba' and l.result = 'open' and l.tip_utc < now()
  ), u as (
    update user_bet_legs l set actual = g.v,
           result = case when g.dnp is not null or g.v is null then 'void'
                         when g.v = g.line then 'push'
                         when (g.v > g.line) = (g.side = 'over') then 'won' else 'lost' end
    from g where g.id = l.id and g.boxed
    returning l.bet_id)
  select count(*) into n_leg from u;

  -- NCAAB legs: final score
  with g as (
    select l.id, l.market, l.side, l.line, (ng.home_score - ng.away_score)::double precision as margin,
           (ng.home_score + ng.away_score)::double precision as total, ng.status
    from user_bet_legs l join ncaab_games ng on ng.game_id = l.game_id
    where l.sport = 'ncaab' and l.result = 'open' and l.tip_utc < now()
      and ng.status in ('STATUS_FINAL', 'STATUS_CANCELED', 'STATUS_POSTPONED') and ng.updated_utc > l.tip_utc
  ), s as (
    select g.id, g.status,
           case g.market when 'total' then g.total else g.margin end as actual,
           case when g.market = 'ml' then case when g.side = 'home' then g.margin else -g.margin end
                when g.market = 'spread' then case when g.side = 'home' then g.margin + g.line else g.line - g.margin end
                when g.side = 'over' then g.total - g.line else g.line - g.total end as d
    from g
  ), u as (
    update user_bet_legs l set actual = s.actual,
           result = case when s.status <> 'STATUS_FINAL' then 'void' when s.d > 0 then 'won' when s.d < 0 then 'lost' else 'push' end
    from s where s.id = l.id
    returning l.bet_id)
  select n_leg + count(*) into n_leg from u;

  for r in select distinct b.id from user_bets b join user_bet_legs l on l.bet_id = b.id
           where b.status = 'open' and not b.manual and l.result <> 'open' loop
    perform ops.bet_settle(r.id);
    n_bet := n_bet + 1;
  end loop;
  return format('clv %s, legs %s, bets %s', n_clv, n_leg, n_bet);
end;
$$;

revoke all on function ops.am_dec(int), ops.nprobit(double precision),
                       ops.sf_at(smallint[], smallint[], smallint[], smallint[], int, int),
                       ops.bet_nba_fair(text, text, text, text, double precision, boolean),
                       ops.bet_ncaab_fair(text, text, text, double precision, boolean), ops.bet_ev(uuid, boolean),
                       ops.bet_price_legs(uuid, boolean), ops.bet_settle(uuid), ops.user_bets_tick()
  from public, anon, authenticated;
revoke all on function public.log_bet(jsonb), public.delete_bet(uuid), public.update_bet(uuid, jsonb),
                       public.settle_bet(uuid, text) from public, anon;
grant execute on function public.log_bet(jsonb), public.delete_bet(uuid), public.update_bet(uuid, jsonb),
                          public.settle_bet(uuid, text) to authenticated;

select cron.schedule('nbaprops-user-bets', '*/15 * * * *', $$select ops.user_bets_tick()$$);
