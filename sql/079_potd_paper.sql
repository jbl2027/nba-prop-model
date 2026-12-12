-- 079: POTD paper run (2026-12-12, user: "lets paper run these strategies"; POTD back on Reddit after the new year).
-- One pick a day per strategy, every price -200 or better. Backtest 11/8-12/11 in the chat of 2026-12-12 (10 AM odds for both
-- sports; college EVs run hot at 10 AM: CBB spreads +3.6% model EV vs +0.2% ROI, NBA edges +3.8% vs +21%, so NBA goes first):
--   night5     night before (~21:30 ET): the top-EV college spread from the night paper rule 'model_night' if EV >= 5%;
--              else 10 AM: the top-EV NBA record edge at a sportsbook priced -200..-110; else the top-EV 10 AM college spread
--              (rules 'model' / 'luck')
--   night3u20  same, night step EV >= 3% and the spread under 20 points
--   morning    no night step (NBA first, else the 10 AM college spread)
-- Paper only: nothing on the site or in posts. Picks are logged once and never changed. Rows before 2026-12-13 = backfill (rebuilt
-- from logged data with the same rules); live from the 12/12 night step (picks for 12/13).
-- Grading: v_potd_paper (service role) joins the NBA record (v_edge_results_props, best offer, morning) / the college paper log.

create table if not exists potd_paper (
  strategy    text not null,                -- night5 | night3u20 | morning
  game_date   date not null,
  step        text not null,                -- night | morning
  sport       text not null,                -- nba | ncaab
  game_id     text not null,
  player_key  text,                         -- nba
  market      text not null,
  side        text not null,                -- nba: over / under; ncaab: home / away
  rule        text,                         -- ncaab paper rule (model_night / model / luck)
  book        text,
  line        real,                         -- nba: prop line; ncaab: the HOME spread (as in ncaab_paper_bets)
  price       int not null,
  ev          real not null,
  pick        text not null,                -- readable pick
  logged_utc  timestamptz not null default now(),
  backfill    boolean not null default false,
  primary key (strategy, game_date)
);
alter table potd_paper enable row level security;
revoke all on potd_paper from public, anon, authenticated;
grant select on potd_paper to service_role;

create table if not exists ops.potd_paper_runs (
  run_date date not null,
  step     text not null,
  ran_utc  timestamptz not null,
  primary key (run_date, step)
);

create or replace function ops.potd_cbb_pick_text(p_game_id text, p_side text, p_line real)
returns text language sql stable set search_path = public, pg_catalog as $$
  select case when p_side = 'home' then coalesce(h.location, g.home_id) else coalesce(a.location, g.away_id) end
         || ' ' || case when (case when p_side = 'home' then p_line else -p_line end) > 0 then '+' else '' end
         || rtrim(to_char(case when p_side = 'home' then p_line else -p_line end, 'FM990.9'), '.')
         || ' (' || coalesce(a.location, g.away_id) || case when g.neutral_site then ' vs ' else ' @ ' end
         || coalesce(h.location, g.home_id) || ')'
  from ncaab_games g
  left join ncaab_teams h on h.espn_team_id = g.home_id
  left join ncaab_teams a on a.espn_team_id = g.away_id
  where g.game_id = p_game_id
$$;

-- p_step 'night': the night picks for p_date (call the evening before, after the night paper log).
-- p_step 'morning': fills every strategy without a pick for p_date (NBA first, else the 10 AM college spread).
create or replace function ops.potd_paper_log(p_date date, p_step text, p_now timestamptz default now(),
                                              p_backfill boolean default false)
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  s record; n int := 0; k int;
begin
  if p_step = 'night' then
    for s in select * from (values ('night5', 0.05::real, false), ('night3u20', 0.03::real, true)) v(strategy, th, u20) loop
      insert into potd_paper (strategy, game_date, step, sport, game_id, market, side, rule, line, price, ev, pick, logged_utc, backfill)
      select s.strategy, p_date, 'night', 'ncaab', b.game_id, b.market, b.side, b.rule, b.line, b.price, b.ev,
             ops.potd_cbb_pick_text(b.game_id, b.side, b.line), p_now, p_backfill
      from ncaab_paper_bets b
      where b.game_date = p_date and b.market = 'spread' and b.rule = 'model_night' and b.price >= -200
        and b.ev >= s.th and (not s.u20 or abs(b.line) < 20)
      order by b.ev desc limit 1
      on conflict do nothing;
      get diagnostics k = row_count; n := n + k;
    end loop;
    return n;
  end if;

  for s in select v.strategy from (values ('night5'), ('night3u20'), ('morning')) v(strategy)
           where not exists (select 1 from potd_paper p where p.strategy = v.strategy and p.game_date = p_date) loop
    insert into potd_paper (strategy, game_date, step, sport, game_id, player_key, market, side, book, line, price, ev, pick,
                            logged_utc, backfill)
    select s.strategy, p_date, 'morning', 'nba', r.game_id, r.player_key, r.market, r.model_side, r.book, r.flag_line,
           r.flag_price, r.ev,
           r.player_name || ' ' || initcap(r.model_side) || ' ' || r.flag_line || ' ' || r.stat || ' (' || r.matchup || ', '
             || r.book || ')', p_now, p_backfill
    from v_edge_results_props r
    where r.game_date = p_date and r.scope = 'best' and r.is_final and r.edge_rule = 'v2' and r.ev is not null
      and r.book not in ('prizepicks', 'fliff') and r.flag_price between -200 and -110
    order by r.ev desc limit 1
    on conflict do nothing;
    get diagnostics k = row_count;
    if k = 0 then
      insert into potd_paper (strategy, game_date, step, sport, game_id, market, side, rule, line, price, ev, pick, logged_utc, backfill)
      select s.strategy, p_date, 'morning', 'ncaab', b.game_id, b.market, b.side, b.rule, b.line, b.price, b.ev,
             ops.potd_cbb_pick_text(b.game_id, b.side, b.line), p_now, p_backfill
      from ncaab_paper_bets b
      where b.game_date = p_date and b.market = 'spread' and b.rule in ('model', 'luck') and b.price >= -200
      order by b.ev desc limit 1
      on conflict do nothing;
      get diagnostics k = row_count;
    end if;
    n := n + k;
  end loop;
  return n;
end;
$$;

-- every 15 min. Night: once tomorrow's night paper log exists (~21:30 ET). Morning: from 10:45 ET once the NBA morning run is
-- 20+ min old (store refreshed) and the 10 AM college log ran; at 12:30 regardless; until 13:30.
create or replace function ops.potd_paper_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d date := et::date;
  t time := et::time;
  msg text := '';
begin
  if t between '21:30' and '23:59'
     and exists (select 1 from ops.ncaab_paper_runs where run_date = d + 1 and mode = 'night')
     and not exists (select 1 from potd_paper where game_date = d + 1 and step = 'night')
     and not exists (select 1 from ops.potd_paper_runs where run_date = d + 1 and step = 'night') then
    insert into ops.potd_paper_runs values (d + 1, 'night', p_now);
    msg := msg || format('night %s for %s; ', ops.potd_paper_log(d + 1, 'night', p_now), d + 1);
  end if;
  if t between '10:45' and '13:30'
     and (select count(*) from potd_paper where game_date = d) < 3
     and not exists (select 1 from ops.potd_paper_runs where run_date = d and step = 'morning')
     and (t >= '12:30'
          or ((exists (select 1 from projections where game_date = d and run_kind = 'live' and mode = 'morning'
                       and asof_utc <= p_now - interval '20 min')
               or not exists (select 1 from games where game_date = d))
              and (exists (select 1 from ops.ncaab_paper_runs where run_date = d and mode = 'am')
                   or not exists (select 1 from ncaab_games where game_date = d)))) then
    insert into ops.potd_paper_runs values (d, 'morning', p_now);
    msg := msg || format('morning %s for %s', ops.potd_paper_log(d, 'morning', p_now), d);
  end if;
  return msg;
end;
$$;

revoke all on function ops.potd_cbb_pick_text(text, text, real), ops.potd_paper_log(date, text, timestamptz, boolean),
  ops.potd_paper_tick(timestamptz) from public, anon, authenticated;

create or replace view public.v_potd_paper as
select p.*,
       coalesce(nr.result, case when cr.outcome > 0 then 'win' when cr.outcome < 0 then 'loss'
                                when cr.outcome = 0 then 'push' end) as result,
       coalesce(nr.profit, cr.profit) as profit,
       coalesce(nr.price_clv, cr.clv_points, cr.clv_prob) as clv
from potd_paper p
left join lateral (
  select r.result, case when r.result in ('win', 'loss', 'push') then r.profit end as profit, r.price_clv
  from v_edge_results_props r
  where p.sport = 'nba' and r.game_date = p.game_date and r.game_id = p.game_id and r.player_key = p.player_key
    and r.market = p.market and r.model_side = p.side and r.scope = 'best' and r.is_final and r.edge_rule = 'v2'
  limit 1) nr on true
left join lateral (
  select v.outcome, v.profit, v.clv_points, v.clv_prob
  from v_ncaab_paper v
  where p.sport = 'ncaab' and v.game_date = p.game_date and v.game_id = p.game_id and v.market = p.market
    and v.rule = p.rule and v.side = p.side
  limit 1) cr on true;
revoke all on public.v_potd_paper from public, anon, authenticated;
grant select on public.v_potd_paper to service_role;

-- Backfill 11/8 .. 12/12 from logged data (same rules; night step first).
do $$
declare d date;
begin
  for d in select generate_series(date '2026-11-08', date '2026-12-12', interval '1 day')::date loop
    perform ops.potd_paper_log(d, 'night', now(), true);
    perform ops.potd_paper_log(d, 'morning', now(), true);
  end loop;
end $$;

select cron.schedule('nbaprops-potd-paper', '*/15 * * * *', 'select ops.potd_paper_tick()');

-- Check-in:
-- select strategy, count(*) filter (where result = 'win') w, count(*) filter (where result = 'loss') l,
--        round(sum(profit)::numeric, 2) units, round(100.0 * avg((clv > 0)::int)) beat_close_pct,
--        count(*) filter (where step = 'night') night_picks
-- from v_potd_paper where not backfill group by 1 order by 1;
