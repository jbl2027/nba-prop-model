-- 075: My Bets fair price at any line, logit shift (2026-12-10, user: "fix the calculator too").
-- Same change as sql/074 (Parlay Pieces) and the site's Fair Odds Calculator: the sportsbook consensus is moved from each
-- book's main line to the bettor's line by the LOGIT gap (no-vig vs simulation), not the probability gap, and
-- probabilities are clipped 0.2%..99.8% (was 2%..98%). Near the main line nothing moves; deep alt lines stop getting
-- the main-line gap added on (12/10 Collin Sexton: 10.5+ assists had a 31% "fair" chance vs a 2.5 main line).
-- Bets already logged keep their stored EV; CLV for open bets is computed with this at tip. Needs ops.pclip (sql/074).
-- Rollback: re-run the ops.bet_nba_fair block of sql/063.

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
    sc := case when pu >= 1 then null else ops.pclip(s_o / (1 - pu)) end;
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
           case when has then ops.pclip(ops.sf_at(dd.sf, dd.sf_lo, dd.sf_n, dd.sf_off, si, floor(ln.line)::int + 1)
                                             / nullif(1 - l2.pu2, 0)) end as sc_b
    from lns ln
    cross join lateral (select case when has and ln.line = floor(ln.line)
                                    then greatest(ops.sf_at(dd.sf, dd.sf_lo, dd.sf_n, dd.sf_off, si, floor(ln.line)::int)
                                                - ops.sf_at(dd.sf, dd.sf_lo, dd.sf_n, dd.sf_off, si, floor(ln.line)::int + 1), 0)
                                    else 0 end as pu2) l2
    where ln.nvo is not null and not ln.suspended
  )
  select avg(ops.lgt(ops.pclip(ok.nvo)) - ops.lgt(ok.sc_b)), count(*)::int,
         avg(ok.nvo) filter (where ok.line = p_line),
         mode() within group (order by ok.line)
  into adj, nb, m, ml
  from ok;

  if has and sc is not null and adj is not null then
    f := ops.pclip(ops.expit(ops.lgt(sc) + adj));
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
revoke all on function ops.bet_nba_fair(text, text, text, text, double precision, boolean) from public, anon, authenticated;
