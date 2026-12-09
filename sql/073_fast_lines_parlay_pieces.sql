-- 073: fast odds pulls (Phase 1 of the intraday alerts plan) + Parlay Pieces (user 2026-12-08).
--
-- 1. Fast poller, no GitHub minutes. pg_cron runs ops.fast_tick() every minute. From 10:00 ET until each game tips,
--    it pulls PropLine's event odds for every open game (same request as the hourly lines job: 8 markets x 9 books,
--    main + alt lines) through pg_net, spaced by the day's request budget: every 10 min when it fits, wider on big
--    slates. The cap shared with the hourly NBA job and the college collector goes 700 -> 950 a UTC day. The poller
--    only spends what is left after a reserve for the hourly runs, pre-tip runs and college pulls.
-- 2. Each response is parsed in SQL on the next tick into fast_lines / fast_alt_lines: the CURRENT state per game
--    (each pull replaces that game's rows). Nothing is appended. Every fast row (and parlay_pieces_store) is wiped
--    once the slate is over (from 05:00 ET). prop_lines / prop_alt_lines / the hourly job are unchanged.
-- 3. Edge alerts on every fast pull (sportsbooks only; the frozen rule of nbaprops/alerts.py): a live v2 flag that
--    wasn't a 10 AM record flag, first appearance, tip 30+ min away, EV >= 8% -> ntfy now; EV 5-8% -> sent if still
--    flagged with EV >= 5% at the game's next fast pull. Logged in edge_alerts (payload src 'fast'). PrizePicks slips
--    and the morning summary stay in the hourly Python job. Needs the Vault secret ntfy_topic (none = no fast alerts).
-- 4. Parlay Pieces (Sharp tool): every sportsbook alt rung (milestones + alternate over/under, all 8 stats) priced with
--    the Fair Odds Calculator's probability (v2 edge tier: sportsbook consensus moved to the rung with our simulated
--    shape, then the c x shrink sim lean). +EV rungs (best price across books) in parlay_pieces_store, recomputed per
--    game after every fast pull, hourly pull or new projection run. parlay_pieces() = Sharp: everything; else top 2.
-- 5. Paper log: ~10:30 ET each +EV piece at EV >= 5%, -1000..+300, 2+ books, one per player + stat + side (the
--    highest-EV rung), with the last pre-tip price next morning; v_parlay_pieces_plays grades it. Service role only.
-- Needs 025, 036/047 (ops.clogit, ops.amer_imp), 042, 044 (nv_side), 061 (paywall_tier), 063 (ops.sf_at, ops.am_dec),
-- 072 (edge_alerts). Re-runnable.

-- ---------------------------------------------------------------- tables
create table if not exists public.fast_lines (
  game_id text not null, book text not null, market text not null, propline_player_id text not null,
  player_key text, player_name text, line real not null, over_price int, under_price int,
  suspended boolean not null default false, fetched_at timestamptz not null,
  primary key (game_id, book, market, propline_player_id, line)
);
create table if not exists public.fast_alt_lines (
  game_id text not null, book text not null, market text not null, kind text not null, propline_player_id text not null,
  player_key text, line real not null, variant text, over_price int, under_price int,
  suspended boolean not null default false, fetched_at timestamptz not null,
  primary key (game_id, book, market, kind, propline_player_id, line)
);
create table if not exists ops.fast_fetches (
  request_id    bigint primary key,
  game_id       text not null,
  et_date       date not null,
  requested_utc timestamptz not null,
  minutes_to_tip real,
  interval_min  int,
  status_code   int,
  parsed_utc    timestamptz,
  main_rows     int,
  alt_rows      int,
  alerts        int,
  daily_used    int
);
create index if not exists fast_fetches_game on ops.fast_fetches (game_id, requested_utc desc);
create table if not exists ops.fast_alert_pending (
  alert_date    date not null,
  key           text not null,               -- game|player|market|side (edge_alerts key)
  game_id       text not null,
  first_seen_at timestamptz not null,
  primary key (alert_date, key)
);
create table if not exists public.parlay_pieces_store (
  game_date   date not null,
  game_id     text not null,
  tip_utc     timestamptz not null,
  matchup     text,
  team        text,
  player_key  text not null,
  player_name text,
  market      text not null,
  side        text not null,
  line        real not null,
  best_book   text not null,
  best_price  int not null,
  n_books     int not null,
  books       jsonb not null,
  main_line   real,
  p           double precision not null,     -- our chance (v2 edge tier), P(side | no push)
  fair        double precision not null,     -- the market alone moved to this rung, P(side | no push)
  push        double precision not null default 0,
  ev          double precision not null,     -- per unit at best_price
  src         text not null,                 -- fast | hourly
  lines_at    timestamptz,
  computed_utc timestamptz not null,
  primary key (game_id, player_key, market, side, line)
);
create index if not exists parlay_pieces_store_date on public.parlay_pieces_store (game_date, ev desc);
create table if not exists ops.parlay_pieces_runs (
  game_id      text primary key,
  computed_utc timestamptz not null,
  src          text,
  n_rows       int
);
create table if not exists public.parlay_pieces_plays (
  game_date   date not null,
  game_id     text not null,
  player_key  text not null,
  player_name text,
  market      text not null,
  side        text not null,
  line        real not null,
  book        text not null,
  price       int not null,
  n_books     int,
  p           double precision,
  fair        double precision,
  ev          double precision,
  tip_utc     timestamptz,
  logged_utc  timestamptz not null,
  close_price int,
  closed_utc  timestamptz,
  primary key (game_date, game_id, player_key, market, side)
);
create table if not exists ops.parlay_pieces_paper_runs (
  run_date  date primary key,
  logged    int,
  logged_utc timestamptz not null
);
alter table public.fast_lines enable row level security;
alter table public.fast_alt_lines enable row level security;
alter table public.parlay_pieces_store enable row level security;
alter table public.parlay_pieces_plays enable row level security;
alter table ops.fast_fetches enable row level security;
alter table ops.fast_alert_pending enable row level security;
alter table ops.parlay_pieces_runs enable row level security;
alter table ops.parlay_pieces_paper_runs enable row level security;
revoke all on public.fast_lines, public.fast_alt_lines, public.parlay_pieces_store, public.parlay_pieces_plays
  from public, anon, authenticated;
revoke all on ops.fast_fetches, ops.fast_alert_pending, ops.parlay_pieces_runs, ops.parlay_pieces_paper_runs
  from public, anon, authenticated;

-- ---------------------------------------------------------------- helpers
create or replace function ops.fast_market(k text) returns text language sql immutable as $$
  select case k when 'player_points' then 'pts' when 'player_rebounds' then 'reb' when 'player_assists' then 'ast'
                when 'player_threes' then 'fg3m' when 'player_points_rebounds_assists' then 'pra'
                when 'player_points_rebounds' then 'pr' when 'player_points_assists' then 'pa'
                when 'player_rebounds_assists' then 'ra' end
$$;
create or replace function ops.fast_si(m text) returns int language sql immutable as $$
  select case m when 'pts' then 2 when 'reb' then 3 when 'ast' then 4 when 'fg3m' then 5 when 'pra' then 9
                when 'pr' then 10 when 'pa' then 11 when 'ra' then 12 end
$$;
create or replace function ops.expit(x double precision) returns double precision language sql immutable as $$
  select 1.0 / (1.0 + exp(-x))
$$;
create or replace function ops.lgt(p double precision) returns double precision language sql immutable as $$
  select ln(p / (1 - p))
$$;
create or replace function ops.book_label(b text) returns text language sql immutable as $$
  select case b when 'draftkings' then 'DraftKings' when 'fanduel' then 'FanDuel' when 'betmgm' then 'BetMGM'
                when 'fanatics' then 'Fanatics' when 'betrivers' then 'BetRivers' when 'hardrock' then 'Hard Rock'
                when 'pinnacle' then 'Pinnacle' when 'fliff' then 'Fliff' when 'prizepicks' then 'PrizePicks' else b end
$$;
create or replace function ops.stat_label(m text) returns text language sql immutable as $$
  select case m when 'pts' then 'PTS' when 'reb' then 'REB' when 'ast' then 'AST' when 'fg3m' then '3PM'
                when 'pra' then 'PRA' when 'pr' then 'P+R' when 'pa' then 'P+A' when 'ra' then 'R+A' else m end
$$;
create or replace function ops.am_txt(p int) returns text language sql immutable as $$
  select case when p > 0 then '+' || p else p::text end
$$;

-- ---------------------------------------------------------------- 2. parse one event-odds response (same rules as nbaprops/lines.py)
create or replace function ops.fast_parse(p_game text, p_body jsonb, p_fetched timestamptz)
returns int[]
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  nm int; na int;
  books text[] := array['draftkings', 'fanduel', 'betmgm', 'pinnacle', 'fanatics', 'betrivers', 'hardrock', 'prizepicks', 'fliff'];
begin
  delete from fast_lines where game_id = p_game;
  insert into fast_lines (game_id, book, market, propline_player_id, player_key, player_name, line, over_price,
                          under_price, suspended, fetched_at)
  with mk as (
    select b->>'key' as book, m->>'key' as mkey, m->>'suspended_at' is not null as susp, m->'outcomes' as outs
    from jsonb_array_elements(coalesce(p_body->'bookmakers', '[]'::jsonb)) b,
         jsonb_array_elements(coalesce(b->'markets', '[]'::jsonb)) m
    where b->>'key' = any(books) and ops.fast_market(m->>'key') is not null
      and coalesce(m->>'line_type', 'main') = 'main' and m->>'period' is null
  ), oc as (
    select mk.book, mk.mkey, mk.susp, o->>'player_id' as pid, o->>'description' as pname,
           (o->>'point')::real as point, lower(o->>'name') as side, (o->>'price')::numeric as price
    from mk, jsonb_array_elements(coalesce(mk.outs, '[]'::jsonb)) o
    where o->>'point' is not null and o->>'player_id' is not null and coalesce(o->>'line_type', 'main') = 'main'
  ), g as (
    select book, mkey, pid, point, max(pname) as pname, bool_or(susp) as susp,
           max(price) filter (where side = 'over') as op, max(price) filter (where side = 'under') as up
    from oc group by book, mkey, pid, point
  )
  select p_game, g.book, ops.fast_market(g.mkey), g.pid,
         coalesce(pp.player_key, case when g.pid ~ '^nba:[0-9]+$' then substr(g.pid, 5) end), g.pname, g.point,
         round(g.op)::int, round(g.up)::int, g.susp, p_fetched
  from g left join prop_players pp on pp.propline_player_id = g.pid
  where (g.op is not null or g.up is not null) and abs(coalesce(g.op, 0)) <= 2000 and abs(coalesce(g.up, 0)) <= 2000
  on conflict do nothing;
  get diagnostics nm = row_count;

  delete from fast_alt_lines where game_id = p_game;
  insert into fast_alt_lines (game_id, book, market, kind, propline_player_id, player_key, line, variant, over_price,
                              under_price, suspended, fetched_at)
  with mk as (
    select b->>'key' as book, m->>'key' as mkey, m->>'line_type' as kind, m->>'suspended_at' is not null as susp,
           m->'outcomes' as outs
    from jsonb_array_elements(coalesce(p_body->'bookmakers', '[]'::jsonb)) b,
         jsonb_array_elements(coalesce(b->'markets', '[]'::jsonb)) m
    where b->>'key' = any(books) and ops.fast_market(m->>'key') is not null
      and m->>'line_type' in ('milestone', 'alternate') and m->>'period' is null
  ), oc as (
    select mk.book, mk.mkey, mk.kind, mk.susp, o->>'player_id' as pid, (o->>'price')::numeric as price,
           o->>'dfs_odds_type' as vt,
           case when mk.kind = 'milestone' then (substring(o->>'name' from '^\s*(\d+)\+'))::int - 0.5
                else (o->>'point')::real end as point,
           case when mk.kind = 'milestone' then 'over' else lower(o->>'name') end as side
    from mk, jsonb_array_elements(coalesce(mk.outs, '[]'::jsonb)) o
    where o->>'player_id' is not null and o->>'price' is not null
  ), g as (
    select book, mkey, kind, pid, point, bool_or(susp) as susp,
           max(price) filter (where side = 'over') as op, max(price) filter (where side = 'under') as up,
           max(vt) filter (where side = 'over') as vt
    from oc where point is not null group by book, mkey, kind, pid, point
  )
  select p_game, g.book, ops.fast_market(g.mkey), g.kind, g.pid,
         coalesce(pp.player_key, case when g.pid ~ '^nba:[0-9]+$' then substr(g.pid, 5) end), g.point, g.vt,
         round(g.op)::int, round(g.up)::int, g.susp, p_fetched
  from g left join prop_players pp on pp.propline_player_id = g.pid
  where (g.op is not null or g.up is not null) and abs(coalesce(g.op, 0)) <= 20000 and abs(coalesce(g.up, 0)) <= 20000
  on conflict do nothing;
  get diagnostics na = row_count;
  return array[nm, na];
end;
$$;
revoke all on function ops.fast_parse(text, jsonb, timestamptz) from public, anon, authenticated;

-- ---------------------------------------------------------------- 3a. live v2 flags on the fast lines (sql/007 edge_calc, 'current')
create or replace function ops.fast_edges(p_game text, p_now timestamptz default now())
returns table (game_id text, game_date date, tip_utc timestamptz, matchup text, player_key text, player_name text,
               market text, book text, line double precision, side text, price int, rule_ev double precision,
               p_side double precision, best_play boolean, flagged boolean)
language sql stable
set search_path = public, ops, pg_catalog
as $$
with cfg as (select r.* from edge_rule_config r where r.id = 1),
pv as (
  select distinct on (p.player_key) p.*
  from projections p
  where p.game_id = p_game and p.run_kind = 'live' and p.asof_utc < p.tip_utc and p.asof_utc <= p_now
  order by p.player_key, p.asof_utc desc
),
l0 as (
  select f.*, case when f.book = 'prizepicks' then -119 else f.over_price end as op,
         case when f.book = 'prizepicks' then -119 else f.under_price end as up
  from fast_lines f where f.game_id = p_game and f.player_key is not null
),
l1 as (
  select l0.*, ops.amer_imp(l0.op) / nullif(ops.amer_imp(l0.op) + ops.amer_imp(l0.up), 0) as nv,
         row_number() over (partition by l0.book, l0.market, l0.propline_player_id
                            order by abs(coalesce(ops.amer_imp(l0.op) / nullif(ops.amer_imp(l0.op) + ops.amer_imp(l0.up), 0), 0.5) - 0.5),
                                     l0.line) as rn
  from l0
),
b as (
  select v.game_id, v.game_date, v.tip_utc, v.player_key, v.player_name, v.mode,
         case when v.is_home then v.opp || ' @ ' || v.team else v.team || ' @ ' || v.opp end as matchup,
         l.book, l.market, l.line::double precision as line, l.op, l.up, l.suspended, l.nv,
         ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(l.market), floor(l.line)::int + 1) as s_over,
         ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(l.market), floor(l.line)::int) as s_line
  from pv v
  join l1 l on l.player_key = v.player_key and l.rn = 1
  join projection_dists d on d.run_id = v.run_id and d.game_id = v.game_id and d.player_key = v.player_key
),
c as (
  select b.*, case when b.line = floor(b.line) then greatest(b.s_line - b.s_over, 0) else 0 end as pu
  from b
),
c2 as (
  select c.*, case when c.pu >= 1 then null else least(greatest(c.s_over / (1 - c.pu), 0.02), 0.98) end as sc
  from c
),
h as (
  select c2.*, avg(case when c2.book not in ('prizepicks', 'underdog', 'fliff') and not c2.suspended and c2.nv is not null
                             and c2.sc is not null then c2.nv - c2.sc end)
                 over (partition by c2.player_key, c2.market) as adj
  from c2
),
i as (
  select h.*, case when h.adj is null or h.sc is null then null else least(greatest(h.sc + h.adj, 0.02), 0.98) end as fair,
         cfg.c_fit, cfg.edge_shrink, cfg.best_shrink, cfg.edge_ev_min, cfg.best_ev_min, cfg.live_from,
         coalesce(z.center, 0) as ctr
  from h cross join cfg left join edge_rule_centers z on z.market = h.market
),
k as (
  select i.*,
         case when i.fair is not null then ops.expit(ops.lgt(i.fair) + i.c_fit * i.edge_shrink * (ops.lgt(i.sc) - ops.lgt(i.fair) - i.ctr)) end as pe,
         case when i.fair is not null then ops.expit(ops.lgt(i.fair) + i.c_fit * i.best_shrink * (ops.lgt(i.sc) - ops.lgt(i.fair) - i.ctr)) end as pb,
         ops.am_dec(i.op) as dov, ops.am_dec(i.up) as dun
  from i
),
m as (
  select k.*,
         greatest((1 - k.pu) * (k.pe * k.dov - 1), (1 - k.pu) * ((1 - k.pe) * k.dun - 1)) as ev,
         case when (k.pe * k.dov) >= ((1 - k.pe) * k.dun) then 'over' else 'under' end as sd,
         greatest((1 - k.pu) * (k.pb * k.dov - 1), (1 - k.pu) * ((1 - k.pb) * k.dun - 1)) as evb,
         case when (k.pb * k.dov) >= ((1 - k.pb) * k.dun) then 'over' else 'under' end as sdb,
         coalesce(k.pe is not null and k.dov is not null and k.dun is not null and k.book not in ('pinnacle', 'fliff')
                  and not k.suspended, false) as elig
  from k
),
n as (
  select m.*, max(case when m.elig then m.ev end) over (partition by m.player_key, m.market) as prop_ev,
         max(case when m.elig then m.evb end) over (partition by m.player_key, m.market) as prop_evb
  from m
),
o as (
  select n.*, dense_rank() over (partition by n.player_key order by n.prop_ev desc nulls last, n.market) as rk,
         dense_rank() over (partition by n.player_key order by n.prop_evb desc nulls last, n.market) as rkb
  from n
),
q as (
  select o.*, coalesce(o.elig and o.ev >= o.edge_ev_min and o.rk = 1, false) as f_edge,
         coalesce(o.elig and o.evb >= o.best_ev_min and o.rkb = 1, false) as f_best
  from o
  where o.live_from is not null and o.game_date >= o.live_from and o.mode in ('morning', 'pretip')
)
select q.game_id, q.game_date, q.tip_utc, q.matchup, q.player_key, q.player_name, q.market, q.book, q.line,
       s.side, case when s.side = 'over' then q.op else q.up end,
       case when q.f_best and not q.f_edge then q.evb else q.ev end,
       case when s.side = 'over' then (case when q.f_best and not q.f_edge then q.pb else q.pe end)
            else 1 - (case when q.f_best and not q.f_edge then q.pb else q.pe end) end,
       q.f_best, (q.f_edge or q.f_best) and not q.suspended
from q
cross join lateral (select case when q.f_best and not q.f_edge then q.sdb else q.sd end as side) s
$$;
revoke all on function ops.fast_edges(text, timestamptz) from public, anon, authenticated;

-- ---------------------------------------------------------------- 3b. alerts on one game's fast pull
create or replace function ops.fast_send(p_topic text, p_title text, p_body text) returns void
language plpgsql
set search_path = public, ops, pg_catalog
as $$
begin
  perform net.http_post(
    url := 'https://ntfy.sh/',
    body := jsonb_build_object('topic', p_topic, 'title', p_title, 'message', p_body, 'priority', 4,
                               'tags', jsonb_build_array('moneybag'), 'click', 'https://theproppredictor.com/edges'),
    headers := '{"Content-Type": "application/json"}'::jsonb,
    timeout_milliseconds := 15000);
end;
$$;
revoke all on function ops.fast_send(text, text, text) from public, anon, authenticated;

create or replace function ops.fast_alerts(p_game text, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  topic text; d date; r record; pend record; k text; mins double precision; st text; n int := 0;
  seen text[] := '{}';
begin
  select decrypted_secret into topic from vault.decrypted_secrets where name = 'ntfy_topic';
  if topic is null or not exists (select 1 from pg_tables where schemaname = 'public' and tablename = 'edge_alerts') then
    return 0;
  end if;
  select pe.game_date into d from prop_events pe where pe.game_id = p_game;
  if d is null then return 0; end if;
  for r in
    select distinct on (e.player_key, e.market, e.side) e.*
    from ops.fast_edges(p_game, p_now) e
    where e.flagged and e.book <> 'prizepicks' and e.rule_ev is not null and e.tip_utc > p_now
    order by e.player_key, e.market, e.side, e.rule_ev desc
  loop
    k := concat_ws('|', r.game_id, r.player_key, r.market, r.side);
    seen := seen || k;
    continue when exists (select 1 from store_edge_flags f where f.game_date = d and f.version = 'morning'
                          and f.game_id = r.game_id and f.player_key = r.player_key and f.market = r.market
                          and f.model_side = r.side);
    continue when exists (select 1 from edge_alerts a where a.alert_date = d and a.kind = 'sb' and a.key = k);
    mins := extract(epoch from r.tip_utc - p_now) / 60;
    select * into pend from ops.fast_alert_pending fp where fp.alert_date = d and fp.key = k;
    if found then
      st := case when r.rule_ev >= 0.05 and mins >= 30 then 'sent' else 'expired' end;
      delete from ops.fast_alert_pending fp where fp.alert_date = d and fp.key = k;
    else
      st := case when mins < 30 then 'seen' when r.rule_ev >= 0.08 then 'sent' when r.rule_ev >= 0.05 then 'pending' else 'seen' end;
      if st = 'pending' then
        insert into ops.fast_alert_pending values (d, k, p_game, p_now) on conflict do nothing;
        continue;
      end if;
    end if;
    if st = 'sent' then
      perform ops.fast_send(topic,
        format('New edge: %s %s %s %s', r.player_name, initcap(r.side), trim(to_char(r.line, 'FM990.0')), ops.stat_label(r.market)),
        format('%s %s · EV +%s%% · our fair %s', ops.book_label(r.book), ops.am_txt(r.price), to_char(100 * r.rule_ev, 'FM990.0'),
               case when r.p_side >= 0.5 then '-' || round(100 * r.p_side / (1 - r.p_side))
                    else '+' || round(100 * (1 - r.p_side) / r.p_side) end)
        || E'\n' || format('%s · tip %s ET', r.matchup, to_char(r.tip_utc at time zone 'America/New_York', 'FMHH12:MI AM'))
        || case when r.best_play then E'\nBest play tier' else '' end);
      n := n + 1;
    end if;
    insert into edge_alerts (alert_date, kind, key, game_id, player_key, player_name, market, side, book, line, price, ev,
                             tip_utc, best_play, status, first_seen_at, sent_at, payload)
    values (d, 'sb', k, r.game_id, r.player_key, r.player_name, r.market, r.side, r.book, r.line, r.price, r.rule_ev,
            r.tip_utc, r.best_play, st, coalesce(pend.first_seen_at, p_now), case when st = 'sent' then p_now end,
            jsonb_build_object('src', 'fast'))
    on conflict (alert_date, kind, key) do nothing;
  end loop;
  -- pending on the previous pull but not flagged now -> expired
  for pend in select * from ops.fast_alert_pending fp where fp.game_id = p_game and fp.alert_date = d and not (fp.key = any(seen)) loop
    insert into edge_alerts (alert_date, kind, key, game_id, status, first_seen_at, payload)
    values (d, 'sb', pend.key, p_game, 'expired', pend.first_seen_at, jsonb_build_object('src', 'fast'))
    on conflict (alert_date, kind, key) do nothing;
    delete from ops.fast_alert_pending fp where fp.alert_date = d and fp.key = pend.key;
  end loop;
  return n;
end;
$$;
revoke all on function ops.fast_alerts(text, timestamptz) from public, anon, authenticated;

-- ---------------------------------------------------------------- 4. Parlay Pieces: every +EV alt rung of one game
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
  adj as (                                     -- consensus offset from the simulation, per player + stat
    select d.player_key, ml.market,
           avg(ml.nvo - least(greatest(
               ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(ml.market), floor(ml.line)::int + 1)
               / nullif(1 - case when ml.line = floor(ml.line) then greatest(
                     ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(ml.market), floor(ml.line)::int)
                   - ops.sf_at(d.sf, d.sf_lo, d.sf_n, d.sf_off, ops.fast_si(ml.market), floor(ml.line)::int + 1), 0) else 0 end, 0),
               0.02), 0.98)) as a,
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
    select p1.*, least(greatest(p1.s_o / nullif(1 - p1.pu, 0), 0.02), 0.98) as sc from p1 where p1.pu < 1
  ),
  p3 as (
    select p2.*, least(greatest(p2.sc + p2.a, 0.02), 0.98) as fo from p2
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

create or replace function ops.pieces_refresh(p_game text, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare n int; s text;
begin
  delete from parlay_pieces_store where game_id = p_game;
  insert into parlay_pieces_store select * from ops.pieces_compute(p_game, p_now) on conflict do nothing;
  get diagnostics n = row_count;
  select max(src) into s from parlay_pieces_store where game_id = p_game;
  insert into ops.parlay_pieces_runs values (p_game, p_now, s, n)
  on conflict (game_id) do update set computed_utc = excluded.computed_utc, src = excluded.src, n_rows = excluded.n_rows;
  return n;
end;
$$;
revoke all on function ops.pieces_refresh(text, timestamptz) from public, anon, authenticated;

-- What the site reads. Sharp: every +EV piece of today's games that haven't tipped. Everyone else: the top 2 by EV
-- (-1000 to +300, the tool's default range); n_hidden = how many more there are.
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
    order by s.ev desc;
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

-- ---------------------------------------------------------------- 5. paper log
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
  insert into ops.parlay_pieces_paper_runs values (p_date, n, p_now) on conflict do nothing;
  return n;
end;
$$;
revoke all on function ops.pieces_paper_log(date, timestamptz) from public, anon, authenticated;

-- Last pre-tip price at the same book and rung: the last fast pull (its rows stay until the wipe), else the hourly
-- job's last row before tip.
create or replace function ops.pieces_paper_close(p_date date, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare n int;
begin
  update parlay_pieces_plays t
     set close_price = c.price, closed_utc = p_now
    from (
      select t2.game_id, t2.player_key, t2.market, t2.side,
             coalesce(
               (select max(case when t2.side = 'over' then f.over_price else f.under_price end)
                from fast_alt_lines f
                where f.game_id = t2.game_id and f.player_key = t2.player_key and f.market = t2.market
                  and f.book = t2.book and f.line = t2.line and f.fetched_at < t2.tip_utc),
               (select case when t2.side = 'over' then a.over_price else a.under_price end
                from prop_alt_lines a
                where a.game_id = t2.game_id and a.player_key = t2.player_key and a.market = t2.market
                  and a.book = t2.book and a.line = t2.line and a.fetched_at < t2.tip_utc
                order by a.fetched_at desc limit 1)) as price
      from parlay_pieces_plays t2
      where t2.game_date = p_date and t2.closed_utc is null) c
   where t.game_date = p_date and t.closed_utc is null and t.game_id = c.game_id and t.player_key = c.player_key
     and t.market = c.market and t.side = c.side;
  get diagnostics n = row_count;
  return n;
end;
$$;
revoke all on function ops.pieces_paper_close(date, timestamptz) from public, anon, authenticated;

create or replace view public.v_parlay_pieces_plays as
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

-- ---------------------------------------------------------------- 1. the tick
create or replace function ops.fast_tick(p_now timestamptz default now(), p_dry_run boolean default false)
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et        timestamp := p_now at time zone 'America/New_York';
  d         date := et::date;
  usage     date := (p_now at time zone 'UTC')::date;
  mid       timestamptz := ((p_now at time zone 'UTC')::date + 1)::timestamp at time zone 'UTC';
  v_cap     int := 950;
  r         record;
  res       int[];
  used      int;
  reserve   double precision;
  need      double precision;
  budget    int;
  ivl       int;
  v_key     text;
  rid       bigint;
  hdr       jsonb;
  du        int;
  n_pull    int := 0;
  n_parse   int := 0;
  n_alert   int := 0;
  n_piece   int := 0;
  msg       text := '';
begin
  -- a. parse responses that have arrived (pg_net keeps them ~6 h); a request with no response after 10 min = lost
  for r in select f.request_id, f.game_id, f.requested_utc, h.status_code, h.content, h.headers
           from ops.fast_fetches f left join net._http_response h on h.id = f.request_id
           where f.parsed_utc is null and (h.id is not null or f.requested_utc < p_now - interval '10 minutes')
           order by f.requested_utc loop
    exit when p_dry_run;
    hdr := r.headers;
    du := nullif(regexp_replace(coalesce(hdr->>'x-daily-used', hdr->>'X-Daily-Used', ''), '\D', '', 'g'), '')::int;
    res := null;
    if r.status_code = 200 then
      begin
        res := ops.fast_parse(r.game_id, r.content::jsonb, r.requested_utc);
      exception when others then
        raise warning 'ops.fast_tick: parse failed for %: %', r.game_id, sqlerrm;
      end;
    end if;
    update ops.fast_fetches
       set status_code = coalesce(r.status_code, 0), parsed_utc = p_now, daily_used = du,
           main_rows = res[1], alt_rows = res[2]
     where request_id = r.request_id;
    if du is not null then
      update prop_api_usage set propline_used = greatest(coalesce(propline_used, 0), du), updated_utc = p_now
       where usage_date = (r.requested_utc at time zone 'UTC')::date;
    end if;
    if res is not null then
      n_parse := n_parse + 1;
      begin
        n_piece := n_piece + ops.pieces_refresh(r.game_id, p_now);
      exception when others then
        raise warning 'ops.fast_tick: pieces failed for %: %', r.game_id, sqlerrm;
      end;
      begin
        du := ops.fast_alerts(r.game_id, p_now);
        n_alert := n_alert + du;
        update ops.fast_fetches set alerts = du where request_id = r.request_id;
      exception when others then
        raise warning 'ops.fast_tick: alerts failed for %: %', r.game_id, sqlerrm;
      end;
    end if;
  end loop;

  -- b. pieces from the hourly job / a new projection run, for games without a newer fast pull
  if not p_dry_run then
    for r in select pe.game_id from prop_events pe
             left join ops.parlay_pieces_runs pr on pr.game_id = pe.game_id
             where pe.game_date = d and pe.tip_utc > p_now
               and (pr.game_id is null
                    or exists (select 1 from prop_alt_lines a where a.game_id = pe.game_id and a.fetched_at > pr.computed_utc)
                    or exists (select 1 from projections p where p.game_id = pe.game_id and p.run_kind = 'live'
                                 and p.game_date = d and p.asof_utc > pr.computed_utc and p.asof_utc <= p_now)) loop
      begin
        n_piece := n_piece + ops.pieces_refresh(r.game_id, p_now);
      exception when others then
        raise warning 'ops.fast_tick: pieces failed for %: %', r.game_id, sqlerrm;
      end;
    end loop;
  end if;

  -- c. paper log (~10:30 ET, once) and yesterday's closing prices (from 03:00 ET)
  if not p_dry_run and et::time between '10:30' and '13:00'
     and not exists (select 1 from ops.parlay_pieces_paper_runs where run_date = d)
     and exists (select 1 from projections p where p.game_date = d and p.run_kind = 'live' and p.mode = 'morning') then
    msg := msg || format('paper logged %s; ', ops.pieces_paper_log(d, p_now));
  end if;
  if not p_dry_run and et::time >= '03:00'
     and exists (select 1 from parlay_pieces_plays where game_date < d and closed_utc is null) then
    for r in select distinct game_date from parlay_pieces_plays where game_date < d and closed_utc is null loop
      msg := msg || format('closed %s for %s; ', ops.pieces_paper_close(r.game_date, p_now), r.game_date);
    end loop;
  end if;

  -- d. nightly wipe (from 05:00 ET, after the closing prices): every fast row of earlier slates
  if not p_dry_run and et::time >= '05:00' then
    delete from fast_lines f using prop_events pe where pe.game_id = f.game_id and pe.game_date < d;
    delete from fast_alt_lines f using prop_events pe where pe.game_id = f.game_id and pe.game_date < d;
    delete from parlay_pieces_store where game_date < d;
    delete from ops.parlay_pieces_runs pr using prop_events pe where pe.game_id = pr.game_id and pe.game_date < d;
    delete from ops.fast_alert_pending where alert_date < d;
    delete from ops.fast_fetches where et_date < d - 7;
  end if;

  -- e. pulls due now: 10:00 ET until tip, spaced by what's left of today's budget after the reserve
  if et::time >= '10:00' then
    select greatest(coalesce(u.requests, 0), coalesce(u.propline_used, 0)) into used
    from prop_api_usage u where u.usage_date = usage;
    used := coalesce(used, 0);
    -- reserve: the hourly job's slots (3 an hour before 14:00 ET) + its pre-tip / closing runs, per game, + college
    select coalesce(sum(ceil(extract(epoch from least(pe.tip_utc, mid) - p_now) / 3600.0)
                        * case when et::time < '14:00' then 3 else 1 end
                        + case when pe.tip_utc <= mid then 2 else 0 end), 0),
           coalesce(sum(greatest(extract(epoch from least(pe.tip_utc, mid) - p_now) / 60.0, 0) / 10.0), 0)
      into reserve, need
    from prop_events pe where pe.game_date = d and pe.tip_utc > p_now + interval '3 minutes';
    reserve := reserve + ceil(extract(epoch from mid - p_now) / 3600.0) + 30;
    budget := floor(v_cap - used - reserve)::int;
    if need > 0 and budget > 0 then
      ivl := greatest(10, (ceil(10.0 * need / budget / 5.0) * 5)::int);
      if ivl <= 60 then
        select decrypted_secret into v_key from vault.decrypted_secrets where name = 'propline_api_key';
        for r in
          select pe.game_id, pe.propline_event_id, pe.tip_utc
          from prop_events pe
          where pe.game_date = d and pe.tip_utc > p_now + interval '3 minutes'
            and not exists (select 1 from ops.fast_fetches f where f.game_id = pe.game_id and f.parsed_utc is null)
            and coalesce((select max(f.requested_utc) from ops.fast_fetches f where f.game_id = pe.game_id), '-infinity'::timestamptz)
                <= p_now - make_interval(mins => ivl) + interval '30 seconds'
          order by pe.tip_utc
          limit least(budget, 8)
        loop
          n_pull := n_pull + 1;
          continue when p_dry_run or v_key is null;
          rid := net.http_get(
            url := format('https://api.prop-line.com/v1/sports/basketball_nba/events/%s/odds', r.propline_event_id),
            params := jsonb_build_object(
              'markets', 'player_points,player_rebounds,player_assists,player_threes,player_points_rebounds_assists,player_points_rebounds,player_points_assists,player_rebounds_assists',
              'bookmakers', 'draftkings,fanduel,betmgm,pinnacle,fanatics,betrivers,hardrock,prizepicks,fliff'),
            headers := jsonb_build_object('X-API-Key', trim(v_key)),
            timeout_milliseconds := 60000);
          insert into ops.fast_fetches (request_id, game_id, et_date, requested_utc, minutes_to_tip, interval_min)
          values (rid, r.game_id, d, p_now, round((extract(epoch from r.tip_utc - p_now) / 60)::numeric, 1), ivl);
          insert into prop_api_usage (usage_date, requests, cap, updated_utc)
          values (usage, 1, v_cap, p_now)
          on conflict (usage_date) do update set requests = prop_api_usage.requests + 1, cap = excluded.cap, updated_utc = p_now;
        end loop;
        if v_key is null then
          raise warning 'ops.fast_tick: Vault secret propline_api_key missing; nothing fetched';
        end if;
        msg := msg || format('every %s min, budget %s; ', ivl, budget);
      end if;
    end if;
  end if;
  return msg || format('pulled %s, parsed %s, alerts %s, pieces %s', n_pull, n_parse, n_alert, n_piece);
end;
$$;
revoke all on function ops.fast_tick(timestamptz, boolean) from public, anon, authenticated;

-- ---------------------------------------------------------------- shared cap 700 -> 950: the college collector too
-- (sql/028's ops.ncaab_tick, unchanged except the cap)
create or replace function ops.ncaab_tick(p_now timestamptz default now(), p_dry_run boolean default false)
returns text[]
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et      timestamp := p_now at time zone 'America/New_York';
  d       date := et::date;
  mm      int := extract(minute from et)::int;
  r       record;
  reasons text[] := '{}';
  why     text;
  key     text;
  rid     bigint;
  books   text := 'pinnacle,draftkings,fanduel,fanatics,betrivers,thescorebet,betonlineag,bovada,kalshi,polymarket';
  used    int;
  usage   date := (p_now at time zone 'UTC')::date;
  hdr     jsonb;
begin
  for r in select f.request_id, f.requested_utc, h.status_code, h.content, h.headers
           from ops.ncaab_fetches f join net._http_response h on h.id = f.request_id
           where f.parsed_utc is null loop
    hdr := r.headers;
    update ops.ncaab_fetches
       set status_code = r.status_code, parsed_utc = p_now,
           daily_used = nullif(regexp_replace(coalesce(hdr->>'x-daily-used', hdr->>'X-Daily-Used', ''), '\D', '', 'g'), '')::int,
           events = case when r.status_code = 200 then jsonb_array_length(r.content::jsonb) end,
           rows_stored = case when r.status_code = 200 then ops.ncaab_parse(r.request_id, r.content::jsonb, r.requested_utc) end
     where request_id = r.request_id;
  end loop;

  if mm between 12 and 16
     and (exists (select 1 from ncaab_events where commence_utc between p_now and p_now + interval '36 hours')
          or not exists (select 1 from ops.ncaab_dispatches where et_date = d)) then
    reasons := reasons || format('slot %s', to_char(date_trunc('hour', et) + interval '12 minutes', 'HH24:MI'));
  end if;
  for r in select distinct commence_utc from ncaab_events
           where commence_utc - p_now between interval '8 minutes' and interval '13 minutes' loop
    reasons := reasons || format('closing %s', to_char(r.commence_utc at time zone 'America/New_York', 'HH24:MI'));
  end loop;
  select coalesce(array_agg(x), '{}') into reasons from unnest(reasons) x
  where not exists (select 1 from ops.ncaab_dispatches where et_date = d and reason = x);
  if cardinality(reasons) = 0 or p_dry_run then
    return reasons;
  end if;

  select greatest(coalesce(requests, 0), coalesce(propline_used, 0)) into used from prop_api_usage where usage_date = usage;
  if coalesce(used, 0) + 1 > 950 then
    raise warning 'ops.ncaab_tick: PropLine daily cap reached; skipped %', reasons;
    return '{}';
  end if;
  select decrypted_secret into key from vault.decrypted_secrets where name = 'propline_api_key';
  if key is null then
    raise warning 'ops.ncaab_tick: Vault secret propline_api_key missing; nothing fetched';
    return '{}';
  end if;

  rid := net.http_get(
    url := 'https://api.prop-line.com/v1/sports/basketball_ncaab/odds',
    params := jsonb_build_object('markets', 'h2h,spreads,totals', 'bookmakers', books),
    headers := jsonb_build_object('X-API-Key', trim(key)),
    timeout_milliseconds := 60000);
  insert into ops.ncaab_fetches (request_id, reason, et_date, requested_utc)
  values (rid, array_to_string(reasons, ', '), d, p_now);
  foreach why in array reasons loop
    insert into ops.ncaab_dispatches values (d, why, rid) on conflict do nothing;
  end loop;
  insert into prop_api_usage (usage_date, requests, cap, updated_utc)
  values (usage, 1, 950, p_now)
  on conflict (usage_date) do update set requests = prop_api_usage.requests + 1, updated_utc = p_now;

  delete from ops.ncaab_fetches where et_date < d - 30;
  delete from ops.ncaab_dispatches where et_date < d - 30;
  return reasons;
end;
$$;
revoke all on function ops.ncaab_tick(timestamptz, boolean) from public, anon, authenticated;

-- ---------------------------------------------------------------- schedule
select cron.unschedule(jobid) from cron.job where jobname = 'nbaprops-fast-lines';
select cron.schedule('nbaprops-fast-lines', '* * * * *', 'select ops.fast_tick()');

-- Rollback: select cron.unschedule('nbaprops-fast-lines');  (the hourly job and everything else keep working)
-- Checks:
--   select ops.fast_tick(now(), true);                               -- dry run: what would be pulled now
--   select game_id, requested_utc, minutes_to_tip, interval_min, status_code, main_rows, alt_rows, alerts, daily_used
--     from ops.fast_fetches order by requested_utc desc limit 20;
--   select count(*), count(distinct game_id) from parlay_pieces_store where game_date = (now() at time zone 'America/New_York')::date;
--   select * from parlay_pieces() limit 20;
--   select * from v_parlay_pieces_plays order by game_date desc, ev desc limit 20;
