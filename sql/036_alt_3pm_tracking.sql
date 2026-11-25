-- 036: live tracking of alt 3PM edge plays (2026-11-11, user; backtest reports/alt3pm_backtest.md). Paper bets only:
-- nothing is shown on the site or posted. Runs inside Supabase (pg_cron, no GitHub Actions minutes).
--   ~10:30 ET  ops.alt3pm_log(today): every 3PM alt rung (sportsbook milestones "k+ threes", Hard Rock alternates;
--              PrizePicks excluded: no real price) at its latest price fetched by then, priced with the MORNING run's
--              Monte Carlo P(X >= k) (projection_dists); kept when expected return >= 5%, P(play) >= 0.9, not low
--              confidence, game not started; one play per player + rung = the best expected return across books.
--   ~03:00 ET  ops.alt3pm_close(yesterday): each play's last price at that book before tip (CLV), stored before the
--              weekly prune can archive the ticks (alt price ticks leave the table after 14 days).
--   v_alt_3pm_plays: graded on the box score (did not play = void), 1 unit at the logged price, CLV in implied pp.
-- Re-runnable. Needs 008 (projection_dists), 025 (prop_alt_lines).

create table if not exists public.alt_3pm_plays (
  game_date    date not null,
  game_id      text not null,
  player_key   text not null,
  player_name  text,
  rung         int not null,                 -- k in "k+ threes" (line k - 0.5)
  book         text not null,
  kind         text not null,                -- milestone | alternate
  price        int not null,                 -- American odds at log time
  p_sim        numeric not null,             -- Monte Carlo P(X >= k), morning run
  ev           numeric not null,             -- expected return per unit at price
  run_id       text not null,
  line_fetched_at timestamptz not null,
  logged_utc   timestamptz not null,
  close_price  int,                          -- same book + rung, last price before tip
  closed_utc   timestamptz,
  primary key (game_date, game_id, player_key, rung)
);
alter table public.alt_3pm_plays enable row level security;
revoke all on public.alt_3pm_plays from public, anon, authenticated;
grant all on public.alt_3pm_plays to service_role;

create or replace function ops.alt3pm_log(p_date date, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  n int;
begin
  insert into alt_3pm_plays (game_date, game_id, player_key, player_name, rung, book, kind, price, p_sim, ev, run_id,
                             line_fetched_at, logged_utc)
  select distinct on (x.game_id, x.player_key, x.rung)
         p_date, x.game_id, x.player_key, x.player_name, x.rung, x.book, x.kind, x.price, x.p_sim, x.ev, x.run_id,
         x.fetched_at, p_now
  from (
    select o.*, case when o.price > 0 then o.price / 100.0 else 100.0 / (-o.price) end as pay,
           o.p_sim * (case when o.price > 0 then o.price / 100.0 else 100.0 / (-o.price) end) - (1 - o.p_sim) as ev
    from (
      select a.game_id, a.player_key, p.player_name, p.run_id, a.book, a.kind, a.over_price as price, a.fetched_at,
             cast(round(a.line + 0.5) as int) as rung,
             case when cast(round(a.line + 0.5) as int) < d.sf_lo[5] then 1.0
                  when cast(round(a.line + 0.5) as int) >= d.sf_lo[5] + d.sf_n[5] then 0.0
                  else d.sf[d.sf_off[5] + cast(round(a.line + 0.5) as int) - d.sf_lo[5] + 1] / 10000.0 end as p_sim
      from (select distinct on (game_id, player_key) * from projections
            where game_date = p_date and run_kind = 'live' and mode = 'morning' and asof_utc < tip_utc
            order by game_id, player_key, asof_utc desc) p
      join projection_dists d on d.run_id = p.run_id and d.game_id = p.game_id and d.player_key = p.player_key
      join (select distinct on (game_id, book, player_key, kind, line) *
            from prop_alt_lines
            where market = 'fg3m' and player_key is not null and fetched_at <= p_now
              and game_id in (select game_id from projections where game_date = p_date)
            order by game_id, book, player_key, kind, line, fetched_at desc) a
        on a.game_id = p.game_id and a.player_key = p.player_key
      where p.tip_utc > p_now and p.p_play >= 0.9 and p.confidence <> 'low'
        and not a.suspended and a.book not in ('prizepicks', 'fliff') and a.over_price is not null and abs(a.over_price) <= 2000
    ) o
  ) x
  where x.ev >= 0.05
  order by x.game_id, x.player_key, x.rung, x.ev desc, x.book
  on conflict do nothing;
  get diagnostics n = row_count;
  return n;
end;
$$;

create or replace function ops.alt3pm_close(p_date date)
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  n int;
begin
  update alt_3pm_plays t
     set close_price = c.over_price, closed_utc = now()
  from (
    select distinct on (a.game_id, a.player_key, a.book, a.kind, a.line)
           a.game_id, a.player_key, a.book, a.kind, cast(round(a.line + 0.5) as int) as rung, a.over_price
    from prop_alt_lines a
    join (select distinct game_id, tip_utc from projections where game_date = p_date) g on g.game_id = a.game_id
    where a.market = 'fg3m' and a.fetched_at < g.tip_utc and a.over_price is not null
    order by a.game_id, a.player_key, a.book, a.kind, a.line, a.fetched_at desc
  ) c
  where t.game_date = p_date and t.close_price is null and c.game_id = t.game_id and c.player_key = t.player_key
    and c.book = t.book and c.kind = t.kind and c.rung = t.rung;
  get diagnostics n = row_count;
  return n;
end;
$$;

-- every 15 min: log today's plays once between 10:30 and 13:00 ET (morning run must exist); close yesterday's from 03:00 ET
create or replace function ops.alt3pm_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d  date := et::date;
  msg text := '';
begin
  if et::time between time '10:30' and time '13:00'
     and not exists (select 1 from alt_3pm_plays where game_date = d)
     and exists (select 1 from projections where game_date = d and run_kind = 'live' and mode = 'morning') then
    msg := msg || format('logged %s for %s; ', ops.alt3pm_log(d, p_now), d);
  end if;
  if et::time >= time '03:00' and exists (select 1 from alt_3pm_plays where game_date = d - 1 and close_price is null) then
    msg := msg || format('closed %s for %s', ops.alt3pm_close(d - 1), d - 1);
  end if;
  return msg;
end;
$$;
revoke all on function ops.alt3pm_log(date, timestamptz), ops.alt3pm_close(date), ops.alt3pm_tick(timestamptz)
  from public, anon, authenticated;

create or replace view public.v_alt_3pm_plays as
select t.*, g.fg3m as actual,
       case when g.fg3m is null then null when g.fg3m >= t.rung then 'win' else 'loss' end as result,
       case when g.fg3m is null then null when g.fg3m >= t.rung
            then (case when t.price > 0 then t.price / 100.0 else 100.0 / (-t.price) end) else -1.0 end as profit,
       case when t.close_price is null then null
            else (case when t.close_price < 0 then -t.close_price / (100.0 - t.close_price) else 100.0 / (t.close_price + 100.0) end)
               - (case when t.price < 0 then -t.price / (100.0 - t.price) else 100.0 / (t.price + 100.0) end) end as clv_implied
from alt_3pm_plays t
left join lateral (
  select pg.fg3m from player_games pg
  where pg.game_id = t.game_id and not pg.did_not_play and coalesce(pg.min, 0) > 0 and not pg.dq_flag
    and (pg.nba_player_id::text = t.player_key or 'e:' || pg.espn_player_id = t.player_key)
  limit 1) g on true;
revoke all on public.v_alt_3pm_plays from public, anon, authenticated;
grant select on public.v_alt_3pm_plays to service_role;

select cron.schedule('nbaprops-alt3pm', '*/15 * * * *', 'select ops.alt3pm_tick()');

-- Check-in query (record by rung, 4+ split, CLV):
-- select case when rung >= 4 then '4+ and up' else '1-3' end as rungs, count(*) as bets,
--        count(*) filter (where result = 'win') as wins, round(sum(profit), 1) as units,
--        round(100 * avg(profit), 1) as roi_pct, round(100 * avg(clv_implied), 2) as avg_clv_pp,
--        round(100.0 * count(*) filter (where clv_implied > 0) / nullif(count(*) filter (where clv_implied <> 0), 0), 1) as moved_our_way_pct
-- from v_alt_3pm_plays where result is not null group by rollup (1) order by 1;
