-- Edge rule v2 (research 2026-11-18, reports/model_fix_2026_11.md): parameters read by sql/007 edge_calc.
-- Run in the Supabase SQL editor BEFORE re-running 007 (and the usual chain after it: 010, 012, 013, 014, 015, 016, 027, 032).
-- Re-runnable: creates the two tables if missing and inserts the starting values only when they are empty.
--
-- v2 probability per offer (main line per book; needs the projection's distribution):
--   sc     = simulated P(over | no push) at the offer's line, clipped to [0.02, 0.98]
--   adj    = mean over sportsbook offers of the prop (not PrizePicks / Underdog, two-sided, not suspended) of (no-vig over - sc)
--   fair   = clip(sc + adj, 0.02, 0.98): the market consensus moved to this offer's line with the simulated shape
--   p      = expit(logit fair + c_fit x shrink x (logit sc - logit fair - center[market]))
--   EV     = (1 - push) x (p_side x decimal - 1); PrizePicks at -119
--   flag   = EV >= ev_min, not Pinnacle (reference price only), not suspended, and the prop is the player's top prop that
--            game by EV (max 1 per player-game). Two tiers: edge (shrink 0.75, EV >= 3%) = the board, best (shrink 0.6,
--            EV >= 4%) = best plays (Edge Results / landing record / public list once live). Walk-forward 11/1-11/17:
--            best 139 bets +5.5% EV vs the close; edge 359 bets +3.5%; the old rule 2,149 bets -1.4%.
-- live_from: game dates >= live_from use v2 for flags / probabilities / strength; null = v1 everywhere (v2 columns are
--   still computed for comparison: v2_flag, v2_flag_best, v2_ev ...). The switch is an UPDATE of this row (service
--   key, no DDL), only on the user's go. Refit c_fit / centers: research/model_fix_2026_11/exp9.py (weekly).
create table if not exists edge_rule_config (
  id            int primary key check (id = 1),
  c_fit         double precision not null,   -- fitted weight on the centered sim gap (logit scale)
  edge_shrink   double precision not null,
  edge_ev_min   double precision not null,
  best_shrink   double precision not null,
  best_ev_min   double precision not null,
  live_from     date,                        -- null = v2 off
  public_from   date,                        -- first slate published live with v2 (sql/043; earlier v2 dates = backtest)
  fit_through   date,
  updated_at    timestamptz not null default now()
);
create table if not exists edge_rule_centers (   -- the sim's average lean per market (logit sc - logit fair)
  market  text primary key,
  center  double precision not null
);
insert into edge_rule_config (id, c_fit, edge_shrink, edge_ev_min, best_shrink, best_ev_min, live_from, fit_through)
select 1, 0.2135, 0.75, 0.03, 0.6, 0.04, null, date '2026-11-17'
where not exists (select 1 from edge_rule_config);
insert into edge_rule_centers (market, center)
select * from (values ('pts', -0.1682), ('reb', -0.2131), ('ast', -0.2491), ('fg3m', -0.1330), ('pra', -0.2629),
                      ('pr', -0.2310), ('pa', -0.2366), ('ra', -0.2944)) as t(market, center)
where not exists (select 1 from edge_rule_centers);
alter table edge_rule_config enable row level security;
alter table edge_rule_centers enable row level security;
revoke all on edge_rule_config, edge_rule_centers from anon, authenticated;
