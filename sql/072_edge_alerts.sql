-- Intraday edge alerts (ntfy), user 2026-12-05; nbaprops/alerts.py, research reports/intraday_alerts_phase0.md.
-- Every alert decision is logged here so the alerts can be graded later: sportsbook alerts (kind 'sb': sent / pending /
-- seen / expired / error), PrizePicks 5-pick Flex slips (kind 'pp_slip': 'morning' baseline + sent slips, legs = leg ids)
-- and the morning's 55%+ PrizePicks legs (kind 'pp_base'). Service role only. Run once in the SQL editor.
create table if not exists public.edge_alerts (
  alert_date    date not null,               -- ET slate date
  kind          text not null check (kind in ('sb', 'pp_slip', 'pp_base')),
  key           text not null,               -- sb: game|player|market|side; pp_base: player|market|side; pp_slip: HHMMSS / 'morning'
  game_id       text,
  player_key    text,
  player_name   text,
  market        text,
  side          text,
  book          text,
  line          double precision,
  price         int,
  ev            double precision,            -- sb: the flag's EV at alert time; pp_slip: slip EV; pp_base: leg probability
  tip_utc       timestamptz,
  best_play     boolean,
  status        text not null,               -- sent | pending | seen | expired | error | baseline
  first_seen_at timestamptz,
  sent_at       timestamptz,
  legs          jsonb,                       -- pp_slip: sorted leg ids
  payload       jsonb,                       -- pp_slip: legs with p / line, Kelly
  primary key (alert_date, kind, key)
);
create table if not exists public.edge_alert_runs (
  run_at      timestamptz primary key,
  alert_date  date not null,
  sent        int not null default 0
);
alter table public.edge_alerts enable row level security;
alter table public.edge_alert_runs enable row level security;
revoke all on public.edge_alerts, public.edge_alert_runs from anon, authenticated;
