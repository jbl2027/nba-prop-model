-- 048: NCAAM model M4 paper tracking (2026-11-19, user; docs/NCAAB_MODEL_PLAN.md, reports/ncaab_m3.md). Paper bets
-- only: nothing on the site or in posts. Runs inside Supabase (pg_cron) except the model itself (ncaab_model.yml).
--   ~08:00-09:45 ET  ops.ncaab_tick dispatches ncaab_model.yml until today's predictions exist (python -m scripts.ncaab
--                    predict -> ncaab_predictions: model margin / total per D1 game, frozen M4 artifacts)
--   ~10:05 ET        ops.ncaab_paper_log(today): the 10 AM ET line per game from PropLine snapshots (sportsbooks, median
--                    line; moneyline = best price per side), put on ESPN's home team, M3 rules (ncaab_rule_config):
--                      spread  edge = a + w x (model margin - market margin), p = Phi(|edge| / sd), bet at -110 if EV >= ev_min
--                      total   same on (model total - market total)
--                      ml      'model': p(home) = Phi((market margin + spread edge) / sd); 'mismatch': Phi(market margin / sd)
--                              (model-free), best price per side, EV >= ev_min
--   ~03:00 ET        ops.ncaab_paper_close(yesterday): Pinnacle's last pre-tip line / price (sportsbook median if none)
--   v_ncaab_paper    graded on the final score + CLV (points for spread / total, no-vig probability for ml)
-- Re-runnable. Needs 028 (ncaab_* tables) and the Vault secret github_lines_pat (sql/011).

create table if not exists public.ncaab_predictions (
  game_id        text primary key,
  game_date      date not null,
  home_id        text not null,
  away_id        text not null,
  neutral_site   boolean,
  model_margin   real not null,               -- home margin (M2 model)
  model_total    real not null,
  ratings_margin real,
  ratings_total  real,
  n_fit_games    int,
  version        text not null,
  created_utc    timestamptz not null
);
create index if not exists ncaab_predictions_date on public.ncaab_predictions (game_date);

create table if not exists public.ncaab_rule_config (
  market   text primary key,                  -- spread | total | ml_model | ml_mismatch
  a        real not null default 0,
  w        real not null default 0,
  sd       real not null default 11.3,
  ev_min   real not null,
  version  text not null
);
insert into public.ncaab_rule_config (market, a, w, sd, ev_min, version) values
  ('spread', 0.0551, 0.2722, 11.323, 0.02, 'ncaab-m4-2026-11-19'),
  ('total', 0.8658, 0.3287, 16.693, 0.04, 'ncaab-m4-2026-11-19'),
  ('ml_model', 0.0551, 0.2722, 11.323, 0.02, 'ncaab-m4-2026-11-19'),
  ('ml_mismatch', 0, 0, 11.323, 0.05, 'ncaab-m4-2026-11-19')
on conflict (market) do nothing;

create table if not exists public.ncaab_paper_bets (
  game_date     date not null,
  game_id       text not null,
  market        text not null,                -- spread | total | ml
  rule          text not null,                -- model | mismatch
  side          text not null,                -- home | away | over | under
  line          real,                         -- spread: home line; total: total; ml: null
  price         int not null,                 -- American (spread / total graded at -110)
  model_value   real,                         -- model margin / total
  market_value  real,                         -- market margin (-home line) / total
  edge          real,                         -- expected points vs the line (spread / total), fair home margin (ml)
  p             real not null,                -- win probability of our side
  ev            real not null,
  n_books       int,
  logged_utc    timestamptz not null,
  close_line    real,                         -- Pinnacle's last pre-tip home line / total
  close_nv      real,                         -- ml: Pinnacle closing no-vig probability of the HOME team
  closed_utc    timestamptz,
  primary key (game_id, market, rule)
);
create table if not exists ops.ncaab_paper_runs (run_date date primary key, logged_utc timestamptz not null, n int);
create table if not exists ops.ncaab_dispatches (et_date date not null, reason text not null, dispatched_utc timestamptz not null,
                                                 request_id bigint, primary key (et_date, reason));
do $$ declare t text; begin
  foreach t in array array['ncaab_predictions', 'ncaab_rule_config', 'ncaab_paper_bets'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from public, anon, authenticated', t);
    execute format('grant all on public.%I to service_role', t);
  end loop;
end $$;

create or replace function ops.ncdf(x double precision)
returns double precision language sql immutable as $$
  -- standard normal CDF (Abramowitz-Stegun 7.1.26 on erf, |error| < 1.5e-7)
  select case when x is null then null else
    0.5 * (1 + sign(x) * (1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t
                              * exp(-(x * x / 2)))) end
  from (select 1 / (1 + 0.3275911 * abs(x) / sqrt(2)) as t) z
$$;

create or replace function ops.ncaab_lines_at(p_date date, p_at timestamptz, p_closing boolean default false)
returns table (game_id text, market text, book text, line double precision, ph int, pa int, fetched_at timestamptz)
language sql stable
set search_path = public, ops, pg_catalog
as $$
  -- each sportsbook's latest line per game + market at p_at (p_closing: last before tip), on ESPN's home team
  with ev as (
    select e.propline_event_id, e.game_id, g.tip_utc, (x.espn_team_id = g.away_id) as flip
    from ncaab_events e
    join ncaab_games g on g.game_id = e.game_id
    left join ncaab_team_xwalk x on x.propline_name = e.home_team
    where g.game_date = p_date
  ), l as (
    select distinct on (ev.game_id, l.book, l.market) ev.game_id, l.market, l.book, l.line, l.price_a, l.price_b,
           l.suspended, l.fetched_at, ev.flip
    from ncaab_lines l join ev on ev.propline_event_id = l.propline_event_id
    where l.book in ('betonlineag', 'betrivers', 'bovada', 'draftkings', 'fanatics', 'fanduel', 'pinnacle', 'thescorebet')
      and l.fetched_at < ev.tip_utc and (p_closing or l.fetched_at <= p_at)
    order by ev.game_id, l.book, l.market, l.fetched_at desc
  )
  select l.game_id, l.market, l.book,
         (case when l.market = 'spread' and l.flip then -l.line else l.line end)::double precision,
         case when l.market <> 'total' and l.flip then l.price_b else l.price_a end,
         case when l.market <> 'total' and l.flip then l.price_a else l.price_b end,
         l.fetched_at
  from l where not l.suspended
$$;

create or replace function ops.ncaab_paper_log(p_date date, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  n int;
  at10 timestamptz := (p_date + time '10:00') at time zone 'America/New_York';
begin
  with ln as (select * from ops.ncaab_lines_at(p_date, least(at10, p_now))),
  med as (
    select game_id, market, percentile_cont(0.5) within group (order by line) as line, count(distinct book) as nb
    from ln where market in ('spread', 'total') and line is not null group by game_id, market
  ),
  mlb as (
    select game_id, max(ph) filter (where abs(ph) <= 3000) as ph, max(pa) filter (where abs(pa) <= 3000) as pa,
           count(distinct book) as nb
    from ln where market = 'ml' and ph is not null and pa is not null group by game_id
  ),
  pr as (
    select p.* from ncaab_predictions p join ncaab_games g on g.game_id = p.game_id
    where p.game_date = p_date and p.created_utc <= p_now and g.tip_utc > p_now
  ),
  cs as (select * from ncaab_rule_config where market = 'spread'),
  ct as (select * from ncaab_rule_config where market = 'total'),
  sp as (                                    -- spread
    select pr.game_id, 'spread'::text as market, 'model'::text as rule, m.line, -110 as price, pr.model_margin as mv,
           -m.line as kv, cs.a + cs.w * (pr.model_margin + m.line) as edge, cs.sd, cs.ev_min, m.nb
    from pr join med m on m.game_id = pr.game_id and m.market = 'spread' cross join cs
  ),
  tt as (                                    -- total
    select pr.game_id, 'total'::text, 'model'::text, m.line, -110, pr.model_total, m.line,
           ct.a + ct.w * (pr.model_total - m.line), ct.sd, ct.ev_min, m.nb
    from pr join med m on m.game_id = pr.game_id and m.market = 'total' cross join ct
  ),
  st as (
    select x.*, ops.ncdf(abs(x.edge) / x.sd) as p from (select * from sp union all select * from tt) x
  ),
  st2 as (
    select st.*, st.p * (1 + 100.0 / 110) - 1 as ev,
           case when st.market = 'spread' then (case when st.edge >= 0 then 'home' else 'away' end)
                else (case when st.edge >= 0 then 'over' else 'under' end) end as side
    from st
  ),
  ml as (                                    -- moneyline: model (spread rule's fair margin) and model-free mismatch
    select pr.game_id, r.market as rmkt, b.ph, b.pa, b.nb, pr.model_margin, -m.line as kv,
           case when r.market = 'ml_model' then -m.line + r.a + r.w * (pr.model_margin + m.line) else -m.line end as fair,
           r.sd, r.ev_min
    from pr join med m on m.game_id = pr.game_id and m.market = 'spread'
    join mlb b on b.game_id = pr.game_id
    cross join (select * from ncaab_rule_config where market in ('ml_model', 'ml_mismatch')) r
  ),
  ml2 as (
    select ml.*, ops.ncdf(ml.fair / ml.sd) as ph_p,
           case when ml.ph > 0 then 1 + ml.ph / 100.0 else 1 + 100.0 / -ml.ph end as dh,
           case when ml.pa > 0 then 1 + ml.pa / 100.0 else 1 + 100.0 / -ml.pa end as da
    from ml
  ),
  ml3 as (
    select ml2.*, ml2.ph_p * ml2.dh - 1 as evh, (1 - ml2.ph_p) * ml2.da - 1 as eva from ml2
  ),
  allb as (
    select game_id, market, rule, side, line, price, mv, kv, edge, p, ev, nb from st2 where ev >= ev_min
    union all
    select game_id, 'ml', case when rmkt = 'ml_model' then 'model' else 'mismatch' end,
           case when evh >= eva then 'home' else 'away' end, null, case when evh >= eva then ph else pa end,
           model_margin, kv, fair, case when evh >= eva then ph_p else 1 - ph_p end, greatest(evh, eva), nb
    from ml3 where greatest(evh, eva) >= ev_min
  )
  insert into ncaab_paper_bets (game_date, game_id, market, rule, side, line, price, model_value, market_value, edge, p, ev,
                                n_books, logged_utc)
  select p_date, game_id, market, rule, side, line, price, mv, kv, edge, p, ev, nb, p_now from allb
  on conflict do nothing;
  get diagnostics n = row_count;
  insert into ops.ncaab_paper_runs values (p_date, p_now, n) on conflict (run_date) do update set logged_utc = excluded.logged_utc, n = excluded.n;
  return n;
end;
$$;

create or replace function ops.ncaab_paper_close(p_date date)
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare n int;
begin
  with ln as (select * from ops.ncaab_lines_at(p_date, now(), true)),
  c as (
    select game_id, market,
           coalesce(max(line) filter (where book = 'pinnacle'),
                    percentile_cont(0.5) within group (order by line)) as cline,
           max(case when book = 'pinnacle' and market = 'ml' and ph is not null and pa is not null then
             (case when ph < 0 then -ph / (100.0 - ph) else 100.0 / (ph + 100) end)
             / ((case when ph < 0 then -ph / (100.0 - ph) else 100.0 / (ph + 100) end)
                + (case when pa < 0 then -pa / (100.0 - pa) else 100.0 / (pa + 100) end)) end) as nv
    from ln group by game_id, market
  )
  update ncaab_paper_bets b set close_line = c.cline, close_nv = c.nv, closed_utc = now()
  from c where b.game_date = p_date and b.closed_utc is null and c.game_id = b.game_id and c.market = b.market;
  get diagnostics n = row_count;
  return n;
end;
$$;

create or replace function ops.ncaab_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d date := et::date;
  t time := et::time;
  slot text := to_char(date_trunc('hour', et) + interval '30 min' * floor(extract(minute from et) / 30), 'HH24:MI');
  pat text; rid bigint; msg text := '';
begin
  -- 1. model predictions: dispatch ncaab_model.yml at most every 30 min, 08:00-09:45 ET, until they exist
  if t between '08:00' and '09:45'
     and exists (select 1 from ncaab_games where game_date = d and status not in ('STATUS_POSTPONED', 'STATUS_CANCELED'))
     and not exists (select 1 from ncaab_predictions where game_date = d)
     and not exists (select 1 from ops.ncaab_dispatches where et_date = d and reason = 'predict ' || slot) then
    select decrypted_secret into pat from vault.decrypted_secrets where name = 'github_lines_pat';
    if pat is null then
      raise warning 'ops.ncaab_tick: Vault secret github_lines_pat missing';
    else
      rid := net.http_post(
        url := 'https://api.github.com/repos/jbl2027/nba-prop-model/actions/workflows/ncaab_model.yml/dispatches',
        body := jsonb_build_object('ref', 'main'),
        headers := jsonb_build_object('Authorization', 'Bearer ' || pat, 'Accept', 'application/vnd.github+json',
                                      'X-GitHub-Api-Version', '2022-11-28', 'Content-Type', 'application/json',
                                      'User-Agent', 'nbaprops-ncaab-scheduler'),
        timeout_milliseconds := 10000);
      insert into ops.ncaab_dispatches values (d, 'predict ' || slot, p_now, rid) on conflict do nothing;
      msg := msg || 'dispatched predict; ';
    end if;
  end if;
  -- 2. paper bets: once, 10:05-13:00 ET, when predictions exist
  if t between '10:05' and '13:00' and exists (select 1 from ncaab_predictions where game_date = d)
     and not exists (select 1 from ops.ncaab_paper_runs where run_date = d) then
    msg := msg || format('logged %s for %s; ', ops.ncaab_paper_log(d, p_now), d);
  end if;
  -- 3. closing lines for yesterday, from 03:00 ET
  if t >= '03:00' and exists (select 1 from ncaab_paper_bets where game_date = d - 1 and closed_utc is null) then
    msg := msg || format('closed %s for %s', ops.ncaab_paper_close(d - 1), d - 1);
  end if;
  delete from ops.ncaab_dispatches where et_date < d - 30;
  return msg;
end;
$$;
revoke all on function ops.ncdf(double precision), ops.ncaab_lines_at(date, timestamptz, boolean),
  ops.ncaab_paper_log(date, timestamptz), ops.ncaab_paper_close(date), ops.ncaab_tick(timestamptz)
  from public, anon, authenticated;

create or replace view public.v_ncaab_paper as
select b.*, g.home_score, g.away_score,
       case when g.home_score is null or g.status <> 'STATUS_FINAL' then null
            when b.market = 'spread' then sign((g.home_score - g.away_score + b.line) * (case when b.side = 'home' then 1 else -1 end))
            when b.market = 'total' then sign((g.home_score + g.away_score - b.line) * (case when b.side = 'over' then 1 else -1 end))
            else sign((g.home_score - g.away_score) * (case when b.side = 'home' then 1 else -1 end)) end as outcome,  -- 1 win, -1 loss, 0 push
       case when g.home_score is null or g.status <> 'STATUS_FINAL' then null
            when (case when b.market = 'spread' then (g.home_score - g.away_score + b.line) * (case when b.side = 'home' then 1 else -1 end)
                       when b.market = 'total' then (g.home_score + g.away_score - b.line) * (case when b.side = 'over' then 1 else -1 end)
                       else (g.home_score - g.away_score) * (case when b.side = 'home' then 1 else -1 end) end) > 0
              then (case when b.price > 0 then b.price / 100.0 else 100.0 / -b.price end)
            when (case when b.market = 'spread' then (g.home_score - g.away_score + b.line)
                       when b.market = 'total' then (g.home_score + g.away_score - b.line) else 1 end) = 0 then 0.0
            else -1.0 end as profit,
       case when b.market = 'spread' and b.close_line is not null
              then (b.line - b.close_line) * (case when b.side = 'home' then 1 else -1 end)
            when b.market = 'total' and b.close_line is not null
              then (b.close_line - b.line) * (case when b.side = 'over' then 1 else -1 end) end as clv_points,
       case when b.market = 'ml' and b.close_nv is not null
              then (case when b.side = 'home' then b.close_nv else 1 - b.close_nv end)
                   - (case when b.price < 0 then -b.price / (100.0 - b.price) else 100.0 / (b.price + 100) end) end as clv_prob
from ncaab_paper_bets b
join ncaab_games g on g.game_id = b.game_id;
revoke all on public.v_ncaab_paper from public, anon, authenticated;
grant select on public.v_ncaab_paper to service_role;

select cron.schedule('nbaprops-ncaab-model', '*/15 * * * *', 'select ops.ncaab_tick()');

-- Check-in (by market / rule):
-- select market, rule, count(*) bets, count(*) filter (where outcome = 1) wins, count(*) filter (where outcome = -1) losses,
--        round(sum(profit), 1) units, round(100 * avg(profit), 1) roi_pct, round(avg(clv_points)::numeric, 2) clv_pts,
--        round(100 * avg(clv_prob)::numeric, 2) clv_pp,
--        round(100.0 * count(*) filter (where coalesce(clv_points, clv_prob) > 0)
--              / nullif(count(*) filter (where coalesce(clv_points, clv_prob) <> 0), 0), 1) clv_plus_pct
-- from v_ncaab_paper where profit is not null group by 1, 2 order by 1, 2;

-- Dry run for a past date (nothing written): the 10 AM lines the log would use
-- select market, count(*), count(distinct game_id) from ops.ncaab_lines_at(date '2026-11-18', (date '2026-11-18' + time '10:00') at time zone 'America/New_York') group by 1;
