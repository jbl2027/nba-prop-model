-- 064: My Bets step 2 (2026-11-27, user): parlays (same-game correlation), PrizePicks entries (Flex / Power payout tables),
-- logged from the bet slip, the Boost Calculator and the PrizePicks Optimizer. Run after sql/063. Re-runnable.
--
-- Parlay EV / CLV: P(all legs) = product of each leg's fair P, times the same pairwise correlation adjustment the Boost
--   Calculator uses (src/lib/boost.ts legCorr / allHit: 2nd-order Bahadur on the research corr.py table), capped at the
--   smallest leg; at the bet's own price (the book's parlay price, boost applied). Voided / pushed legs drop out.
-- PrizePicks entry (kind 'dfs'): dfs_payouts = the whole payout table the member played ({"6": {"6": 25, "5": 2, "4": 0.4}, ...},
--   multiplier of the stake returned). EV = sum over k of P(exactly k hits) x payout[n][k] - 1 (independent legs, each leg's
--   fair P). Graded: voided / tied legs drop the entry to the next size down (PrizePicks' rule), payout[n'][hits]; fewer
--   than 2 live legs = refund (void).
-- ev_model: the model's leg probabilities in place of the market's (NBA legs; null when any leg has none).

alter table public.user_bets drop constraint if exists user_bets_kind_check;
alter table public.user_bets add constraint user_bets_kind_check check (kind in ('single', 'parlay', 'dfs'));
alter table public.user_bets add column if not exists dfs_type text check (dfs_type is null or dfs_type in ('flex', 'power'));
alter table public.user_bets add column if not exists dfs_payouts jsonb;
alter table public.user_bets add column if not exists total_odds_typed boolean not null default false;  -- parlay price typed over the legs' product
alter table public.user_bet_legs add column if not exists team text;

-- ---------------------------------------------------------------- correlation (same numbers as src/lib/boost.ts)
create or replace function ops.leg_corr(m1 text, m2 text, same_player boolean, same_team boolean, s1 text, s2 text)
returns double precision language sql immutable as $$
  with kk as (select case when m1 < m2 then m1 || '|' || m2 else m2 || '|' || m1 end as key2),
  c as (
    select case
      when same_player then coalesce((select v from (values
          ('ast|fg3m', 0.067), ('ast|pra', 0.285), ('ast|pts', 0.089), ('ast|reb', 0.15), ('fg3m|pra', 0.41), ('fg3m|pts', 0.517),
          ('fg3m|reb', 0.042), ('pra|pts', 0.715), ('pra|reb', 0.369), ('pts|reb', 0.134), ('pa|pts', 0.8), ('pr|pts', 0.8),
          ('pa|pra', 0.85), ('pr|pra', 0.85)) t(key, v) where t.key = (select key2 from kk)), 0.3)
      when same_team then coalesce((select v from (values ('ast|fg3m', 0.045), ('ast|pts', 0.038), ('pts|pts', -0.043)) t(key, v)
                                    where t.key = (select key2 from kk)), 0)
      else 0 end as v)
  select (case when s1 is not null and s2 is not null and s1 <> s2 then -v else v end)::double precision from c
$$;

-- ---------------------------------------------------------------- EV of a bet: mode 'log' (market at log), 'model', 'close'
create or replace function ops.bet_ev_mode(p_bet uuid, p_mode text) returns double precision
language plpgsql stable security definer set search_path = public, ops, pg_catalog as $$
declare
  b    user_bets%rowtype;
  ls   record;
  ps   double precision[] := '{}';
  pf   double precision := 1;        -- product of (1 - push)
  pall double precision := 1;
  adj  double precision := 1;
  pmin double precision := 1;
  pr   double precision;
  gm   text[] := '{}'; pk text[] := '{}'; tm text[] := '{}'; mk text[] := '{}'; sd text[] := '{}';
  n    int := 0; i int; j int; c double precision;
  dist double precision[]; nd double precision[]; k int; ev double precision; tbl jsonb;
begin
  select * into b from user_bets where id = p_bet;
  if not found then return null; end if;
  for ls in select * from user_bet_legs where bet_id = p_bet and result not in ('void', 'push') order by leg_no loop
    pr := case p_mode when 'close' then ls.fair_close when 'model' then ls.model_p else ls.fair_log end;
    if pr is null then return null; end if;
    pr := least(greatest(pr, 1e-6), 1 - 1e-6);
    n := n + 1; ps := ps || pr; pall := pall * pr; pmin := least(pmin, pr);
    pf := pf * (1 - coalesce(case when p_mode = 'close' then ls.push_close else ls.push_log end, 0));
    gm := gm || coalesce(ls.game_id, ''); pk := pk || coalesce(ls.player_key, ''); tm := tm || coalesce(ls.team, '');
    mk := mk || coalesce(ls.market, ''); sd := sd || coalesce(ls.side, '');
  end loop;
  if n = 0 then return null; end if;

  if b.kind = 'dfs' then
    tbl := b.dfs_payouts -> n::text;
    if tbl is null then return null; end if;
    dist := array[1.0::double precision];
    for i in 1 .. n loop
      nd := array_fill(0.0::double precision, array[i + 1]);
      for k in 0 .. i - 1 loop
        nd[k + 1] := nd[k + 1] + dist[k + 1] * (1 - ps[i]);
        nd[k + 2] := nd[k + 2] + dist[k + 1] * ps[i];
      end loop;
      dist := nd;
    end loop;
    ev := -1;
    for k in 0 .. n loop ev := ev + dist[k + 1] * coalesce((tbl ->> k::text)::double precision, 0); end loop;
    return ev;
  end if;

  if b.kind = 'parlay' then
    for i in 1 .. n loop for j in i + 1 .. n loop
      if gm[i] <> '' and gm[i] = gm[j] and mk[i] <> '' and mk[j] <> '' then
        c := ops.leg_corr(mk[i], mk[j], pk[i] <> '' and pk[i] = pk[j], tm[i] <> '' and tm[i] = tm[j], nullif(sd[i], ''), nullif(sd[j], ''));
        if c <> 0 then adj := adj + c * sqrt((1 - ps[i]) * (1 - ps[j]) / (ps[i] * ps[j])); end if;
      end if;
    end loop; end loop;
    pall := least(greatest(pall * adj, 0), pmin);
  end if;
  return pf * (pall * (1 + (ops.am_dec(b.odds) - 1) * (1 + coalesce(b.boost_pct, 0) / 100.0)) - 1);
end;
$$;

-- 063's callers (tick, update_bet) keep their signature.
create or replace function ops.bet_ev(p_bet uuid, p_close boolean) returns double precision
language sql stable security definer set search_path = public, ops, pg_catalog as $$
  select ops.bet_ev_mode(p_bet, case when p_close then 'close' else 'log' end)
$$;

-- ---------------------------------------------------------------- logging (063 + parlays / PrizePicks entries)
-- p = {kind: single | parlay | dfs, source, book, stake, unit_usd, odds, boost_pct, notes, edited, total_odds_typed,
--      dfs_type, dfs_payouts, legs: [{sport, game_id, player_key, player_name, market, side, line, odds, label, matchup}]}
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
  sp   text; gid text; gd date; tip timestamptz; mu text; mk text; sd text; ln_ double precision; tmv text;
  v_odds int; r record; v_late boolean := false; v_pay jsonb := p -> 'dfs_payouts';
begin
  if uid is null then raise exception 'sign in to track bets'; end if;
  if paywall_tier() <> 'sharp' then raise exception 'My Bets is a Sharp feature'; end if;
  if v_kind not in ('single', 'parlay', 'dfs') then raise exception 'unknown bet type'; end if;
  if v_kind = 'single' and n <> 1 then raise exception 'a single bet has 1 leg'; end if;
  if v_kind = 'parlay' and (n < 2 or n > 12) then raise exception 'a parlay needs 2-12 legs'; end if;
  if v_kind = 'dfs' and (n < 2 or n > 6) then raise exception 'a PrizePicks entry has 2-6 picks'; end if;
  if v_kind = 'dfs' and (jsonb_typeof(v_pay) is distinct from 'object' or v_pay -> n::text is null) then
    raise exception 'payouts for a % -pick entry are missing', n; end if;
  if (select count(*) from user_bets where user_id = uid and created_at > now() - interval '1 day') >= 300 then
    raise exception 'daily limit reached'; end if;
  v_odds := coalesce((p ->> 'odds')::int, (p -> 'legs' -> 0 ->> 'odds')::int);
  if v_odds is null then raise exception 'odds required'; end if;

  insert into user_bets (user_id, kind, source, book, stake, unit_usd, odds, boost_pct, notes, edited, total_odds_typed, dfs_type, dfs_payouts)
  values (uid, v_kind, left(p ->> 'source', 30), left(p ->> 'book', 40), (p ->> 'stake')::numeric,
          nullif(p ->> 'unit_usd', '')::numeric, v_odds, nullif(p ->> 'boost_pct', '')::numeric,
          nullif(left(p ->> 'notes', 500), ''), coalesce((p ->> 'edited')::boolean, false),
          coalesce((p ->> 'total_odds_typed')::boolean, false),
          case when v_kind = 'dfs' then coalesce(p ->> 'dfs_type', 'flex') end, case when v_kind = 'dfs' then v_pay end)
  returning id into bid;

  for lg in select * from jsonb_array_elements(p -> 'legs') loop
    i := i + 1;
    sp := coalesce(lg ->> 'sport', 'other'); gid := lg ->> 'game_id'; mk := lg ->> 'market'; sd := lg ->> 'side';
    ln_ := nullif(lg ->> 'line', '')::double precision;
    gd := null; tip := null; mu := null; tmv := null;
    if sp = 'nba' then
      if mk not in ('pts', 'reb', 'ast', 'fg3m', 'pra', 'pr', 'pa', 'ra', 'stl', 'blk', 'tov') or sd not in ('over', 'under')
         or ln_ is null or lg ->> 'player_key' is null then raise exception 'NBA leg needs player, market, side, line'; end if;
      select g.game_date, g.tip_utc, g.away || ' @ ' || g.home into gd, tip, mu from games g where g.game_id = gid;
      if gd is null then raise exception 'unknown NBA game'; end if;
      select pj.team into tmv from projections pj where pj.game_id = gid and pj.player_key = lg ->> 'player_key' order by pj.asof_utc desc limit 1;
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
      if coalesce(lg ->> 'label', '') = '' then raise exception 'describe each leg'; end if;
    end if;
    if tip is not null and tip <= now() then v_late := true; end if;

    insert into user_bet_legs (bet_id, user_id, leg_no, sport, game_id, game_date, tip_utc, matchup, player_key, player_name,
                               market, side, line, odds, label, team)
    values (bid, uid, i, sp, case when sp = 'other' then null else gid end, coalesce(gd, nullif(lg ->> 'game_date', '')::date),
            tip, coalesce(mu, left(lg ->> 'matchup', 80)), case when sp = 'nba' then lg ->> 'player_key' end,
            left(lg ->> 'player_name', 80), left(mk, 40), sd, ln_, nullif(lg ->> 'odds', '')::int, left(lg ->> 'label', 200), tmv);
  end loop;

  update user_bets set late = v_late where id = bid;
  perform ops.bet_price_legs(bid, false);
  update user_bets set ev_market = ops.bet_ev_mode(bid, 'log'), ev_model = ops.bet_ev_mode(bid, 'model') where id = bid;

  select b.id, b.ev_market, b.ev_model, b.late into r from user_bets b where b.id = bid;
  return jsonb_build_object('id', r.id, 'ev_market', r.ev_market, 'ev_model', r.ev_model, 'late', r.late);
end;
$$;

-- ---------------------------------------------------------------- settling (063 + PrizePicks entries)
create or replace function ops.bet_settle(p_bet uuid) returns void
language plpgsql volatile security definer set search_path = public, ops, pg_catalog as $$
declare b user_bets%rowtype; st text; dec double precision; d2 double precision; n_live int; n_won int; mult double precision;
begin
  select * into b from user_bets where id = p_bet;
  if b.kind = 'dfs' then
    if exists (select 1 from user_bet_legs where bet_id = p_bet and result = 'open') then
      st := case when exists (select 1 from user_bet_legs where bet_id = p_bet and result = 'lost')
                      and b.dfs_type = 'power' then 'lost' else 'open' end;
      mult := case when st = 'lost' then 0 end;
    else
      select count(*) filter (where result in ('won', 'lost')), count(*) filter (where result = 'won') into n_live, n_won
      from user_bet_legs where bet_id = p_bet;
      if n_live < 2 then st := 'void'; mult := 1;
      else
        mult := (b.dfs_payouts -> n_live::text ->> n_won::text)::double precision;
        if mult is null and b.dfs_payouts -> n_live::text is null then st := 'open';   -- no table for that size: set it by hand
        else mult := coalesce(mult, 0); st := case when mult > 1 then 'won' when mult = 1 then 'push' else 'lost' end; end if;
      end if;
    end if;
    update user_bets set status = st,
           result_units = case when st = 'open' or mult is null then null else b.stake * (mult - 1) end,
           settled_at = case when st = 'open' then null else coalesce(settled_at, now()) end
    where id = p_bet;
    return;
  end if;

  select case when bool_or(result = 'lost') then 'lost' when bool_or(result = 'open') then 'open'
              when bool_and(result = 'void') then 'void' when bool_and(result in ('void', 'push')) then 'push'
              else 'won' end
  into st from user_bet_legs where bet_id = p_bet;
  dec := ops.am_dec(b.odds);
  if b.kind = 'parlay' and st = 'won' and exists (select 1 from user_bet_legs where bet_id = p_bet and result in ('void', 'push')) then
    -- reduced parlay: the winning legs' own prices when every one was given, else the full price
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

-- PrizePicks: a tie counts as a dropped pick, like a DNP (graded legs are re-marked void for dfs entries).
create or replace function ops.user_bets_dfs_ties() returns void
language sql volatile security definer set search_path = public, pg_catalog as $$
  update user_bet_legs l set result = 'void'
  from user_bets b where b.id = l.bet_id and b.kind = 'dfs' and l.result = 'push'
$$;

-- Settle every open bet with a graded leg (063's tick settles only after a leg changes; dfs needs ties first).
create or replace function ops.user_bets_tick2() returns text
language plpgsql volatile security definer set search_path = public, ops, pg_catalog as $$
declare t text;
begin
  t := ops.user_bets_tick();
  perform ops.user_bets_dfs_ties();
  perform ops.bet_settle(b.id) from user_bets b
  where b.kind = 'dfs' and b.status = 'open' and not b.manual
    and exists (select 1 from user_bet_legs l where l.bet_id = b.id and l.result <> 'open');
  return t;
end;
$$;

revoke all on function ops.leg_corr(text, text, boolean, boolean, text, text), ops.bet_ev_mode(uuid, text),
                       ops.user_bets_dfs_ties(), ops.user_bets_tick2() from public, anon, authenticated;
revoke all on function public.log_bet(jsonb) from public, anon;
grant execute on function public.log_bet(jsonb) to authenticated;

select cron.schedule('nbaprops-user-bets', '*/15 * * * *', $$select ops.user_bets_tick2()$$);
