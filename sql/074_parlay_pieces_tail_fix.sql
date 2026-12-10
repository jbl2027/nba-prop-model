-- 074: Parlay Pieces tail fix (2026-12-10, user: "theres nothing in the parlay pieces table").
--
-- Bug 1 (site, frontend fix): Sharp got every piece sorted by EV, PostgREST stops at 1,000 rows, and the top 1,000 were
-- all longshots (+300 to +5000) that the tool's default -1000..+300 filter hides -> an empty table.
-- Bug 2 (here): 073 moved the consensus to each rung by ADDING the main-line gap (no-vig - sim) to the sim probability.
-- Fine near the main line, wrong in the tails: Collin Sexton 12/10 (sim 16 min, books ~30): sim P(ast > 2.5) 0.29 vs
-- consensus 0.58 -> +0.29 added to every rung, so 10.5+ assists (sim ~0, floored at 0.02) became a 31% "fair" chance at
-- +5000 = +960% EV. 1,033 of 5,744 pieces had EV > 100%.
-- Now: the gap is applied in LOGIT space (fair = expit(logit(sim at rung) + mean over books of (logit no-vig - logit sim at
-- that book's main line))), probabilities clipped to 0.002..0.998 instead of 0.02..0.98. Same result at the main line;
-- tails stay tails. The v2 model step (c_fit x edge_shrink x centered gap) is unchanged.
-- Also: re-computes today's pieces and re-runs today's paper log (its 10:30 rows used the bad math).
-- Rollback: re-run section 4 of sql/073.

create or replace function ops.pclip(p double precision) returns double precision language sql immutable as $$
  select least(greatest(p, 0.002), 0.998)
$$;

create or replace function ops.pieces_compute(p_game text, p_now timestamptz default now())
returns setof public.parlay_pieces_store
language plpgsql stable
set search_path = public, ops, pg_catalog
as $$
declare
  fast_at timestamptz; hourly_at timestamptz; use_fast boolean;
begin
  select max(f.fetched_at) into fast_at from fast_alt_lines f where f.game_id = p_game;
  select max(a.fetched_at) into hourly_at from prop_alt_lines a where a.game_id = p_game and a.fetched_at <= p_now;
  use_fast := fast_at is not null and fast_at >= coalesce(hourly_at, '-infinity'::timestamptz);
  return query
  with cfg as (select r.* from edge_rule_config r where r.id = 1),
  pv as (
    select distinct on (p.player_key) p.*
    from projections p
    where p.game_id = p_game and p.run_kind = 'live' and p.asof_utc < p.tip_utc and p.asof_utc <= p_now
    order by p.player_key, p.asof_utc desc
  ),
  d as (
    select v.*, pd.sf, pd.sf_lo, pd.sf_n, pd.sf_off,
           case when v.is_home then v.opp || ' @ ' || v.team else v.team || ' @ ' || v.opp end as mu
    from pv v join projection_dists pd on pd.run_id = v.run_id and pd.game_id = v.game_id and pd.player_key = v.player_key
    where v.tip_utc > p_now and v.p_play >= 0.9 and v.confidence is distinct from 'low'
  ),
  ml0 as (                                     -- main lines: the newer source's current rows
    select f.book, f.market, f.player_key, f.propline_player_id, f.line::double precision as line, f.over_price,
           f.under_price, f.suspended, f.fetched_at
    from fast_lines f where use_fast and f.game_id = p_game and f.player_key is not null
    union all
    select x.book, x.market, x.player_key, x.propline_player_id, x.line::double precision, x.over_price, x.under_price,
           x.suspended, x.fetched_at
    from (select distinct on (l.book, l.market, l.propline_player_id) l.*
          from prop_lines l
          where not use_fast and l.game_id = p_game and l.player_key is not null and l.fetched_at <= p_now
          order by l.book, l.market, l.propline_player_id, l.fetched_at desc) x
  ),
  ml as (
    select ml0.*, public.nv_side(ml0.over_price, ml0.under_price, 'over') as nvo,
           row_number() over (partition by ml0.book, ml0.market, ml0.propline_player_id
                              order by abs(coalesce(public.nv_side(ml0.over_price, ml0.under_price, 'over'), 0.5) - 0.5), ml0.line) as rn
    from ml0
    where ml0.book not in ('prizepicks', 'underdog', 'fliff') and not ml0.suspended
      and ml0.over_price is not null and ml0.under_price is not null
      and abs(ml0.over_price) <= 2000 and abs(ml0.under_price) <= 2000
  ),
  adj as (                                     -- consensus offset from the simulation in logit space, per player + stat
    select d.player_key, ml.market,
           avg(ops.lgt(ops.pclip(ml.nvo)) - ops.lgt(ops.pclip(
               ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(ml.market), floor(ml.line)::int + 1)
               / nullif(1 - case when ml.line = floor(ml.line) then greatest(
                     ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(ml.market), floor(ml.line)::int)
                   - ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(ml.market), floor(ml.line)::int + 1), 0) else 0 end, 0)
           ))) as a,
           mode() within group (order by ml.line) as main_line,
           max(ml.fetched_at) as lines_at
    from d join ml on ml.player_key = d.player_key and ml.rn = 1 and ml.nvo is not null
    group by d.player_key, ml.market
  ),
  al0 as (                                     -- alt rungs: the newer source's current rows
    select f.book, f.market, f.kind, f.player_key, f.line::double precision as line, f.over_price, f.under_price,
           f.suspended, f.fetched_at
    from fast_alt_lines f where use_fast and f.game_id = p_game and f.player_key is not null
    union all
    select x.book, x.market, x.kind, x.player_key, x.line::double precision, x.over_price, x.under_price, x.suspended, x.fetched_at
    from (select distinct on (a.book, a.market, a.kind, a.propline_player_id, a.line) a.*
          from prop_alt_lines a
          where not use_fast and a.game_id = p_game and a.player_key is not null and a.fetched_at <= p_now
          order by a.book, a.market, a.kind, a.propline_player_id, a.line, a.fetched_at desc) x
  ),
  al as (                                      -- one row per book + rung + side (a book can list a rung twice: best price)
    select al0.book, al0.market, al0.player_key, al0.line, s.side, max(s.price)::int as price
    from al0
    cross join lateral (values ('over', al0.over_price), ('under', al0.under_price)) s(side, price)
    where al0.book not in ('prizepicks', 'underdog', 'fliff', 'pinnacle') and not al0.suspended
      and s.price is not null and abs(s.price) <= 5000 and al0.line > 0
    group by al0.book, al0.market, al0.player_key, al0.line, s.side
  ),
  rg as (
    select al.market, al.player_key, al.line, al.side, count(*)::int as nb, max(al.price) as best,
           (array_agg(al.book order by al.price desc, al.book))[1] as bbook,
           jsonb_agg(jsonb_build_object('book', al.book, 'price', al.price) order by al.price desc, al.book) as bks
    from al group by al.market, al.player_key, al.line, al.side
  ),
  pr as (
    select rg.*, d.game_id as gid, d.game_date as gdate, d.tip_utc as tip, d.mu, d.team as tm, d.player_name as pname,
           adj.a, adj.main_line as mline, adj.lines_at as lat,
           ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(rg.market), floor(rg.line)::int + 1) as s_o,
           ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(rg.market), floor(rg.line)::int) as s_l,
           cfg.c_fit, cfg.edge_shrink, coalesce(z.center, 0) as ctr
    from rg
    join d on d.player_key = rg.player_key
    join adj on adj.player_key = rg.player_key and adj.market = rg.market
    cross join cfg
    left join edge_rule_centers z on z.market = rg.market
  ),
  p1 as (
    select pr.*, case when pr.line = floor(pr.line) then greatest(pr.s_l - pr.s_o, 0) else 0 end as pu from pr
  ),
  p2 as (
    select p1.*, ops.pclip(p1.s_o / nullif(1 - p1.pu, 0)) as sc from p1 where p1.pu < 1
  ),
  p3 as (
    select p2.*, ops.pclip(ops.expit(ops.lgt(p2.sc) + p2.a)) as fo from p2
  ),
  p4 as (
    select p3.*, ops.expit(ops.lgt(p3.fo) + p3.c_fit * p3.edge_shrink * (ops.lgt(p3.sc) - ops.lgt(p3.fo) - p3.ctr)) as po from p3
  ),
  p5 as (
    select p4.*, case when p4.side = 'over' then p4.po else 1 - p4.po end as ps,
           case when p4.side = 'over' then p4.fo else 1 - p4.fo end as fs
    from p4
  )
  select p5.gdate, p5.gid, p5.tip, p5.mu, p5.tm, p5.player_key, p5.pname, p5.market, p5.side, p5.line::real, p5.bbook,
         p5.best, p5.nb, p5.bks, p5.mline::real, p5.ps, p5.fs, p5.pu, (1 - p5.pu) * (p5.ps * ops.am_dec(p5.best) - 1),
         case when use_fast then 'fast' else 'hourly' end, coalesce(fast_at, hourly_at), p_now
  from p5
  where (1 - p5.pu) * (p5.ps * ops.am_dec(p5.best) - 1) >= 0;
end;
$$;
revoke all on function ops.pieces_compute(text, timestamptz) from public, anon, authenticated;
revoke all on function ops.pclip(double precision) from public, anon, authenticated;

-- The site now pages through parlay_pieces() 1,000 rows at a time: give Sharp's list a stable order (ties on EV).
create or replace function public.parlay_pieces(p_date date default null)
returns table (game_id text, tip_utc timestamptz, matchup text, team text, player_key text, player_name text,
               market text, side text, line real, best_book text, best_price int, n_books int, books jsonb,
               main_line real, p double precision, fair double precision, ev double precision, lines_at timestamptz,
               n_hidden int)
language plpgsql stable security definer
set search_path = public, ops, pg_catalog
as $$
declare
  d date := coalesce(p_date, (now() at time zone 'America/New_York')::date);
  t text := paywall_tier();
  tot int;
begin
  if t = 'sharp' then
    return query
    select s.game_id, s.tip_utc, s.matchup, s.team, s.player_key, s.player_name, s.market, s.side, s.line, s.best_book,
           s.best_price, s.n_books, s.books, s.main_line, s.p, s.fair, s.ev, s.lines_at, 0
    from parlay_pieces_store s where s.game_date = d and s.tip_utc > now()
    order by s.ev desc, s.game_id, s.player_key, s.market, s.side, s.line;
    return;
  end if;
  select count(*) into tot from parlay_pieces_store s where s.game_date = d and s.tip_utc > now();
  return query
  select s.game_id, s.tip_utc, s.matchup, s.team, s.player_key, s.player_name, s.market, s.side, s.line, s.best_book,
         s.best_price, s.n_books, s.books, s.main_line, s.p, s.fair, s.ev, s.lines_at, greatest(tot - 2, 0)
  from parlay_pieces_store s
  where s.game_date = d and s.tip_utc > now() and s.best_price between -1000 and 300
  order by s.ev desc, s.best_price
  limit 2;
end;
$$;
revoke all on function public.parlay_pieces(date) from public, anon;
grant execute on function public.parlay_pieces(date) to authenticated, service_role;

-- Recompute today's games now (the next fast pull would do it too).
select g.game_id, ops.pieces_refresh(g.game_id) as pieces
from (select distinct game_id from parlay_pieces_store
      where game_date = (now() at time zone 'America/New_York')::date and tip_utc > now()) g;

-- Today's paper log (10:30 ET) used the bad math: clear it and log again from the fixed store.
delete from parlay_pieces_plays where game_date = (now() at time zone 'America/New_York')::date;
delete from ops.parlay_pieces_paper_runs where run_date = (now() at time zone 'America/New_York')::date;
select ops.pieces_paper_log((now() at time zone 'America/New_York')::date) as logged;
