-- 083: Parlay Pieces paper log, second rule "one per player" (2026-12-16, user).
-- The base rule (073) logs one play per player + stat + side, so a player's PTS / P+R / PRA / P+A overs are logged
-- together and win or lose together (12/11: one game, 18 legs, 0-18). Rule 2 = the single highest-EV play per player
-- per game among plays at 3+ books (2-book plays went -20.6% ROI 12/10-12/15, 82 plays). Same EV >= 5% and price
-- window, so every rule-2 play is already a row of the base log: it is a flag, not a second table. Backfilled for every
-- logged date (the flag only reads what was logged at ~10:30 ET, no hindsight). Paper only, not on the site.
-- Re-runnable.

alter table public.parlay_pieces_plays add column if not exists one_per_player boolean not null default false;

create or replace function ops.pieces_paper_flag(p_date date)
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare n int;
begin
  update parlay_pieces_plays t set one_per_player = (t.game_id, t.player_key, t.market, t.side) in (
    select distinct on (x.game_id, x.player_key) x.game_id, x.player_key, x.market, x.side
    from parlay_pieces_plays x
    where x.game_date = p_date and x.n_books >= 3
    order by x.game_id, x.player_key, x.ev desc, x.price, x.market)
  where t.game_date = p_date;
  select count(*) into n from parlay_pieces_plays where game_date = p_date and one_per_player;
  return n;
end;
$$;
revoke all on function ops.pieces_paper_flag(date) from public, anon, authenticated;

create or replace function ops.pieces_paper_log(p_date date, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare n int;
begin
  insert into parlay_pieces_plays (game_date, game_id, player_key, player_name, market, side, line, book, price, n_books,
                                   p, fair, ev, tip_utc, logged_utc)
  select distinct on (s.game_id, s.player_key, s.market, s.side)
         s.game_date, s.game_id, s.player_key, s.player_name, s.market, s.side, s.line, s.best_book, s.best_price,
         s.n_books, s.p, s.fair, s.ev, s.tip_utc, p_now
  from parlay_pieces_store s
  where s.game_date = p_date and s.tip_utc > p_now and s.ev >= 0.05 and s.best_price between -1000 and 300
    and s.n_books >= 2
  order by s.game_id, s.player_key, s.market, s.side, s.ev desc, s.best_price
  on conflict do nothing;
  get diagnostics n = row_count;
  perform ops.pieces_paper_flag(p_date);
  insert into ops.parlay_pieces_paper_runs values (p_date, n, p_now) on conflict do nothing;
  return n;
end;
$$;
revoke all on function ops.pieces_paper_log(date, timestamptz) from public, anon, authenticated;

-- the view's t.* is fixed at creation: recreate it to carry the new column (same definition as 073)
drop view if exists public.v_parlay_pieces_plays;
create view public.v_parlay_pieces_plays as
select t.*, g.actual,
       case when g.actual is null then null
            when g.actual = t.line then 'push'
            when (t.side = 'over') = (g.actual > t.line) then 'win' else 'loss' end as result,
       case when g.actual is null or g.actual = t.line then 0
            when (t.side = 'over') = (g.actual > t.line) then ops.am_dec(t.price) - 1 else -1 end as profit,
       case when t.close_price is null then null
            else ops.amer_imp(t.close_price) - ops.amer_imp(t.price) end as clv_implied
from parlay_pieces_plays t
left join lateral (
  select case t.market when 'pts' then pg.pts when 'reb' then pg.oreb + pg.dreb when 'ast' then pg.ast
                       when 'fg3m' then pg.fg3m when 'pra' then pg.pts + pg.oreb + pg.dreb + pg.ast
                       when 'pr' then pg.pts + pg.oreb + pg.dreb when 'pa' then pg.pts + pg.ast
                       when 'ra' then pg.oreb + pg.dreb + pg.ast end as actual
  from player_games pg
  where pg.game_id = t.game_id and not pg.did_not_play and coalesce(pg.min, 0) > 0 and not pg.dq_flag
    and (pg.nba_player_id::text = t.player_key or 'e:' || pg.espn_player_id = t.player_key)
  limit 1) g on true;
revoke all on public.v_parlay_pieces_plays from public, anon, authenticated;
grant select on public.v_parlay_pieces_plays to service_role;

-- backfill every logged date
select d, ops.pieces_paper_flag(d) as flagged
from (select distinct game_date as d from parlay_pieces_plays) x order by d;

-- check: select one_per_player, count(*), sum(profit), round(100 * sum(profit) / count(*), 1) as roi
--        from v_parlay_pieces_plays where result is not null group by 1;
