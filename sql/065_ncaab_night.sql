-- 065: NCAAM night-before run + new paper rules (2026-11-28, user: "build all 4, post at night right away";
-- reports/ncaab_review_2026_11_27.md). Paper tracking only, except the night college POST (content.yml ncaab-night).
--   ~21:00 ET  ops.ncaab_model_tick dispatches ncaab_model.yml for TOMORROW (inputs date = tomorrow, daily = true: ESPN
--              results first, so tonight's finished games are in the ratings). Retries each 30-min slot until 22:45.
--   ~21:30 ET  once tomorrow's night predictions exist: paper rule 'model_night' / 'mismatch_night' at the lines up
--              right then (games where a team is still playing tonight are skipped: back-to-back tournament days),
--              and content.yml task ncaab-night (shortlist -> NCAAB agent -> Reddit / X / Threads / IG posts).
--   morning    the 08:00-09:45 predict now re-runs after a night run (it used to skip when ANY predictions existed).
--   10:05 ET   + rule 'luck' (spread, from 2026-12-01): bet against the team with the bigger 3-point luck
--              ((3P% - 3P% allowed) minus the opponent's) when it is 7.5+ points and both teams have 5+ games; 10 AM
--              median line, best line for that side, -110 grading like every spread rule.
--   v_ncaab_paper_tiers  v_ncaab_paper + tier labels: 'core' (model spread on the home or neutral side, |line| < 16),
--              'total6' (model total, EV >= 6%), 'ml_open' (opener moneylines).
-- Re-runnable. Needs 048, 049, 051, 052.

-- ---------------------------------------------------------------- 1. paper log with a 'night' mode
create or replace function ops.ncaab_paper_log(p_date date, p_now timestamptz default now(), p_mode text default 'am')
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  n int;
  at10 timestamptz := (p_date + time '10:00') at time zone 'America/New_York';
  at_t timestamptz := case when p_mode = 'night' then p_now else least(at10, p_now) end;
  sfx text := case p_mode when 'open' then '_open' when 'night' then '_night' else '' end;
begin
  with ln as (select * from ops.ncaab_lines_at(p_date, at_t, case when p_mode = 'open' then 'first' else 'at' end)),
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
      and (p_mode <> 'night' or not exists (      -- night: a team still playing tonight -> its numbers aren't final
            select 1 from ncaab_games t
            where t.game_date = p_date - 1 and t.status not in ('STATUS_FINAL', 'STATUS_POSTPONED', 'STATUS_CANCELED')
              and (t.home_id in (g.home_id, g.away_id) or t.away_id in (g.home_id, g.away_id))))
  ),
  cs as (select * from ncaab_rule_config where market = 'spread'),
  ct as (select * from ncaab_rule_config where market = 'total'),
  sp as (
    select pr.game_id, 'spread'::text as market, 'model'::text as rule, pr.model_margin as mv,
           -m.line as kv, cs.a + cs.w * (pr.model_margin + m.line) as edge, cs.sd, cs.ev_min, m.nb
    from pr join med m on m.game_id = pr.game_id and m.market = 'spread' cross join cs
  ),
  tt as (
    select pr.game_id, 'total'::text, 'model'::text, pr.model_total, m.line,
           ct.a + ct.w * (pr.model_total - m.line), ct.sd, ct.ev_min, m.nb
    from pr join med m on m.game_id = pr.game_id and m.market = 'total' cross join ct
  ),
  st as (select x.*, ops.ncdf(abs(x.edge) / x.sd) as p from (select * from sp union all select * from tt) x),
  st2 as (
    select st.*, st.p * (1 + 100.0 / 110) - 1 as ev,
           case when st.market = 'spread' then (case when st.edge >= 0 then 'home' else 'away' end)
                else (case when st.edge >= 0 then 'over' else 'under' end) end as side
    from st
  ),
  st3 as (    -- the best real line for our side across books, with that book's price for our side
    select st2.*, bl.line, bl.book, bl.price
    from st2
    cross join lateral (
      select ln.line, ln.book, (case when st2.side in ('home', 'over') then ln.ph else ln.pa end) as price
      from ln where ln.game_id = st2.game_id and ln.market = st2.market and ln.line is not null
        and (case when st2.side in ('home', 'over') then ln.ph else ln.pa end) is not null
      order by case st2.side when 'home' then -ln.line when 'away' then ln.line when 'over' then ln.line else -ln.line end,
               (case when st2.side in ('home', 'over') then ln.ph else ln.pa end) desc, ln.book
      limit 1) bl
  ),
  ml as (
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
  ml3 as (select ml2.*, ml2.ph_p * ml2.dh - 1 as evh, (1 - ml2.ph_p) * ml2.da - 1 as eva from ml2),
  allb as (
    select game_id, market, rule || sfx as rule, side, line, price, book, mv, kv, edge, p, ev, nb from st3 where ev >= ev_min
    union all
    select game_id, 'ml', (case when rmkt = 'ml_model' then 'model' else 'mismatch' end) || sfx,
           case when evh >= eva then 'home' else 'away' end, null, case when evh >= eva then ph else pa end, null,
           model_margin, kv, fair, case when evh >= eva then ph_p else 1 - ph_p end, greatest(evh, eva), nb
    from ml3 where greatest(evh, eva) >= ev_min
  )
  insert into ncaab_paper_bets (game_date, game_id, market, rule, side, line, price, book, model_value, market_value, edge,
                                p, ev, n_books, logged_utc)
  select p_date, game_id, market, rule, side, line, price, book, mv, kv, edge, p, ev, nb, p_now from allb
  on conflict do nothing;
  get diagnostics n = row_count;
  insert into ops.ncaab_paper_runs (run_date, logged_utc, n, mode) values (p_date, p_now, n, p_mode)
  on conflict (run_date, mode) do update set logged_utc = excluded.logged_utc, n = excluded.n;
  return n;
end;
$$;
revoke all on function ops.ncaab_paper_log(date, timestamptz, text) from public, anon, authenticated;

-- ---------------------------------------------------------------- 2. 3-point luck rule (model-free)
-- History (m2_preds, vs the close, |luck| >= 0.075, both teams 5+ games): 2020-26 by season 51.2 / 53.5 / 53.2 / 55.9 /
-- 54.1 / 53.4 / 55.3% ATS; Nov 52%, Mar 60%. p = 0.538 (the 2020-26 average) is only a label, not a model output.
create or replace function ops.ncaab_luck_log(p_date date, p_now timestamptz default now())
returns int
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  n int;
  at10 timestamptz := (p_date + time '10:00') at time zone 'America/New_York';
  ssn int := (select max(season) from ncaab_games where game_date = p_date);
begin
  with tg as (               -- this season's finished games before p_date: each team's 3s made / tried, for and against
    select t.team_id, sum(t.fg3m) as m, sum(t.fg3a) as a, sum(o.fg3m) as om, sum(o.fg3a) as oa, count(*) as gp
    from ncaab_team_games t
    join ncaab_team_games o on o.game_id = t.game_id and o.team_id = t.opp_id
    join ncaab_games g on g.game_id = t.game_id
    where g.season = ssn and g.game_date < p_date and g.status = 'STATUS_FINAL'
    group by t.team_id
  ),
  lk as (
    select g.game_id, (h.m::float / nullif(h.a, 0) - h.om::float / nullif(h.oa, 0))
                    - (w.m::float / nullif(w.a, 0) - w.om::float / nullif(w.oa, 0)) as luck,
           least(h.gp, w.gp) as gp
    from ncaab_games g
    join ncaab_predictions p on p.game_id = g.game_id          -- D1 v D1, same games as the model
    join tg h on h.team_id = g.home_id
    join tg w on w.team_id = g.away_id
    where g.game_date = p_date and g.tip_utc > p_now
  ),
  ln as (select * from ops.ncaab_lines_at(p_date, least(at10, p_now), 'at') where market = 'spread' and line is not null),
  med as (select game_id, percentile_cont(0.5) within group (order by line) as line, count(distinct book) as nb
          from ln group by game_id),
  b as (
    select lk.*, med.line as med_line, med.nb, case when lk.luck < 0 then 'home' else 'away' end as side
    from lk join med on med.game_id = lk.game_id
    where abs(lk.luck) >= 0.075 and lk.gp >= 5
  ),
  b2 as (
    select b.*, bl.line, bl.book, bl.price
    from b cross join lateral (
      select ln.line, ln.book, case when b.side = 'home' then ln.ph else ln.pa end as price
      from ln where ln.game_id = b.game_id and (case when b.side = 'home' then ln.ph else ln.pa end) is not null
      order by case when b.side = 'home' then -ln.line else ln.line end,
               (case when b.side = 'home' then ln.ph else ln.pa end) desc, ln.book
      limit 1) bl
  )
  insert into ncaab_paper_bets (game_date, game_id, market, rule, side, line, price, book, model_value, market_value, edge,
                                p, ev, n_books, logged_utc)
  select p_date, game_id, 'spread', 'luck', side, line, price, book, null, -med_line, luck, 0.538,
         0.538 * (1 + 100.0 / 110) - 1, nb, p_now
  from b2
  on conflict do nothing;
  get diagnostics n = row_count;
  insert into ops.ncaab_paper_runs (run_date, logged_utc, n, mode) values (p_date, p_now, n, 'luck')
  on conflict (run_date, mode) do update set logged_utc = excluded.logged_utc, n = excluded.n;
  return n;
end;
$$;
revoke all on function ops.ncaab_luck_log(date, timestamptz) from public, anon, authenticated;

-- ---------------------------------------------------------------- 3. tiers (labels on the graded paper bets)
create or replace view public.v_ncaab_paper_tiers as
select v.*, g.neutral_site,
       case when v.market = 'spread' and v.rule like 'model%' and abs(v.line) < 16
                 and (g.neutral_site or v.side = 'home') then true else false end as tier_core,
       (v.market = 'total' and v.ev >= 0.06) as tier_total6,
       (v.market = 'ml' and v.rule like '%_open') as tier_ml_open
from v_ncaab_paper v join ncaab_games g on g.game_id = v.game_id;
revoke all on public.v_ncaab_paper_tiers from public, anon, authenticated;
grant select on public.v_ncaab_paper_tiers to service_role;

-- ---------------------------------------------------------------- 4. scheduler (replaces 052's tick)
create or replace function ops.ncaab_dispatch(p_workflow text, p_inputs jsonb)
returns bigint
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare pat text;
begin
  select decrypted_secret into pat from vault.decrypted_secrets where name = 'github_lines_pat';
  if pat is null then
    raise warning 'ops.ncaab_dispatch: Vault secret github_lines_pat missing';
    return null;
  end if;
  return net.http_post(
    url := 'https://api.github.com/repos/jbl2027/nba-prop-model/actions/workflows/' || p_workflow || '/dispatches',
    body := jsonb_build_object('ref', 'main') || case when p_inputs is null then '{}'::jsonb else jsonb_build_object('inputs', p_inputs) end,
    headers := jsonb_build_object('Authorization', 'Bearer ' || pat, 'Accept', 'application/vnd.github+json',
                                  'X-GitHub-Api-Version', '2022-11-28', 'Content-Type', 'application/json',
                                  'User-Agent', 'nbaprops-ncaab-scheduler'),
    timeout_milliseconds := 10000);
end;
$$;
revoke all on function ops.ncaab_dispatch(text, jsonb) from public, anon, authenticated;

create or replace function ops.ncaab_model_tick(p_now timestamptz default now())
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  et timestamp := p_now at time zone 'America/New_York';
  d date := et::date;
  tm date := et::date + 1;
  t time := et::time;
  slot text := to_char(date_trunc('hour', et) + interval '30 min' * floor(extract(minute from et) / 30), 'HH24:MI');
  am_from timestamptz := (d + time '03:00') at time zone 'America/New_York';
  night_from timestamptz := (d + time '20:00') at time zone 'America/New_York';
  night_ready boolean;
  msg text := ''; m text;
begin
  -- morning predictions for today (re-run after last night's run, which missed the late games)
  if t between '08:00' and '09:45'
     and exists (select 1 from ncaab_games where game_date = d and status not in ('STATUS_POSTPONED', 'STATUS_CANCELED'))
     and not exists (select 1 from ncaab_predictions where game_date = d and created_utc >= am_from)
     and not exists (select 1 from ops.ncaab_model_dispatches where et_date = d and reason = 'predict ' || slot) then
    insert into ops.ncaab_model_dispatches values (d, 'predict ' || slot, p_now, ops.ncaab_dispatch('ncaab_model.yml', null))
    on conflict do nothing;
    msg := msg || 'dispatched predict; ';
  end if;
  if t between '10:05' and '13:00' and exists (select 1 from ncaab_predictions where game_date = d) then
    foreach m in array array['am', 'open'] loop
      if not exists (select 1 from ops.ncaab_paper_runs where run_date = d and mode = m) then
        msg := msg || format('%s logged %s for %s; ', m, ops.ncaab_paper_log(d, p_now, m), d);
      end if;
    end loop;
    if d >= date '2026-12-01' and not exists (select 1 from ops.ncaab_paper_runs where run_date = d and mode = 'luck') then
      msg := msg || format('luck logged %s for %s; ', ops.ncaab_luck_log(d, p_now), d);
    end if;
  end if;
  -- night before: tomorrow's model (~21:00), then the night paper log + the college post (~21:30)
  if t between '21:00' and '23:30'
     and exists (select 1 from ncaab_games where game_date = tm and status not in ('STATUS_POSTPONED', 'STATUS_CANCELED')) then
    night_ready := exists (select 1 from ncaab_predictions where game_date = tm and created_utc >= night_from);
    if not night_ready and t <= '22:45'
       and not exists (select 1 from ops.ncaab_model_dispatches where et_date = d and reason = 'night ' || slot) then
      insert into ops.ncaab_model_dispatches values (d, 'night ' || slot, p_now,
        ops.ncaab_dispatch('ncaab_model.yml', jsonb_build_object('date', tm::text, 'daily', 'true')))
      on conflict do nothing;
      msg := msg || format('dispatched night predict for %s; ', tm);
    end if;
    if night_ready and t >= '21:30' then
      if not exists (select 1 from ops.ncaab_paper_runs where run_date = tm and mode = 'night') then
        msg := msg || format('night logged %s for %s; ', ops.ncaab_paper_log(tm, p_now, 'night'), tm);
      end if;
      if not exists (select 1 from ops.ncaab_model_dispatches where et_date = d and reason = 'content night')
         and not exists (select 1 from content_posts cp where cp.post_date = tm and cp.slot = 'ncaab') then
        insert into ops.ncaab_model_dispatches values (d, 'content night', p_now,
          ops.ncaab_dispatch('content.yml', jsonb_build_object('task', 'ncaab-night', 'date', tm::text)))
        on conflict do nothing;
        msg := msg || format('dispatched night college post for %s; ', tm);
      end if;
    end if;
  end if;
  if t >= '03:00' and exists (select 1 from ncaab_paper_bets where game_date = d - 1 and closed_utc is null) then
    msg := msg || format('closed %s for %s', ops.ncaab_paper_close(d - 1), d - 1);
  end if;
  delete from ops.ncaab_model_dispatches where et_date < d - 30;
  return msg;
end;
$$;
revoke all on function ops.ncaab_model_tick(timestamptz) from public, anon, authenticated;

-- Check-in (rules incl. model_night / luck, and the tiers):
-- select rule, market, count(*) bets, count(*) filter (where outcome = 1) w, count(*) filter (where outcome = -1) l,
--        round(sum(profit)::numeric, 1) units, round(avg(clv_points)::numeric, 2) clv_pts,
--        round(100.0 * count(*) filter (where coalesce(clv_points, clv_prob) > 0)
--              / nullif(count(*) filter (where coalesce(clv_points, clv_prob) <> 0), 0)) beat_pct
-- from v_ncaab_paper where profit is not null group by 1, 2 order by 2, 1;
-- select 'core' tier, rule, count(*), round(sum(profit)::numeric, 1), round(avg(clv_points)::numeric, 2)
-- from v_ncaab_paper_tiers where tier_core and profit is not null group by 2
-- union all select 'total6', rule, count(*), round(sum(profit)::numeric, 1), round(avg(clv_points)::numeric, 2)
-- from v_ncaab_paper_tiers where tier_total6 and profit is not null group by 2 order by 1, 2;
