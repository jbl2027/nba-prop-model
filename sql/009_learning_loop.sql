-- Milestone 9 learning loop (phase2). Run once in the Supabase SQL editor after 008. Idempotent. Written nightly by
-- the overnight job with NBAPROPS_MONITOR=on (nbaprops/monitor.py). No anon grants (Milestone 10 decides).

-- ---------------------------------------------------------------- error analysis by segment (additive daily sums)
-- Rolling windows = sums over game_date. metric: point (projection - actual: sum_err / sum_abs / sum_sq),
-- dist (hit50 / hit80 coverage counts, sum_crps, sum_err = distribution mean - actual, pit_hist = 10 decile counts),
-- prob (P(stat >= line) reliability: level = decile of P, sum_p / sum_y / sum_brier), pplay (level = report status).
create table if not exists monitor_daily (
  game_date     date not null,
  model_version text not null,
  mode          text not null,               -- morning | pretip
  metric        text not null,
  segment       text not null,               -- all | min_bucket | position | venue | confidence | injury_report |
                                             -- team_changer | spread | status | <stat>>=<line>
  level         text not null,
  stat          text not null,               -- min pts reb ast fg3m stl blk tov pra pr pa ra ('-' for pplay)
  n             int not null,
  sum_err       real,
  sum_abs       real,
  sum_sq        real,
  hit50         int,
  hit80         int,
  sum_crps      real,
  pit_hist      int[],
  sum_p         real,
  sum_y         real,
  sum_brier     real,
  computed_utc  timestamptz not null,
  primary key (game_date, model_version, mode, metric, segment, level, stat)
);
create index if not exists monitor_daily_date on monitor_daily (game_date);
alter table monitor_daily enable row level security;

-- ---------------------------------------------------------------- drift / watch-list alerts
create table if not exists model_alerts (
  alert_key    text primary key,              -- <kind>:<stat or item>, one row per condition
  kind         text not null,                 -- bias | mae | cov80 | cov50 | dist_mean_bias | reliability | pplay |
                                              -- retrain_due | audit_due | challenger
  stat         text not null,
  severity     text not null,                 -- alert (spec 8.5: forced retrain) | warn (watch list) | info
  status       text not null,                 -- open | resolved
  first_seen   date not null,
  last_seen    date not null,
  resolved_on  date,
  value        real,
  threshold    real,
  message      text not null,
  action       text,
  updated_utc  timestamptz not null
);
alter table model_alerts enable row level security;

-- ---------------------------------------------------------------- champion / challenger (nightly shadow scoring)
create table if not exists challenger_status (
  challenger   text not null,                 -- m7-rates
  asof_date    date not null,
  days         int not null,
  n            int not null,
  overall      real not null,                 -- shadow / champion relative error (mean over the 7 core stats)
  p_value      real not null,                 -- game-clustered bootstrap P(overall >= 1)
  worse_stats  text,
  checks       jsonb not null,
  decision     text not null,                 -- keep champion | frozen (season-start freeze) | eligible (user decides)
  computed_utc timestamptz not null,
  primary key (challenger, asof_date)
);
alter table challenger_status enable row level security;
