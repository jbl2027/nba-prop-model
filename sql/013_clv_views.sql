-- CLV page views: CLV counted once per prop (best offer), per-book CLV for the By Book table, closing only after
-- tip, preseason/test excluded, no Price CLV for PrizePicks/Underdog. Run in the Supabase SQL editor after 007 and 010
-- (and again after any re-run of 007, which drops these views). v_clv itself is unchanged.
-- Creates views only; changes no existing object. anon gets SELECT on the v_clv_* views; clv_closing_main is internal.
--
-- Flags: morning flags from v_edge_flags (live runs only: edge_pairs keeps run_kind = 'live'), games of season type
-- regular / playin / playoffs only (preseason excluded).
-- Closing line: prop_closing_lines (sql/010): the game's last closing snapshot strictly before tip, else the last
-- pre-tip snapshot; used ONLY once the game has tipped (tip_utc <= now()), so a game inside its final 30 min shows
-- no closing line yet. Per book the main line = the line whose no-vig price is closest to 50% (then the lower line).
-- PrizePicks / Underdog: prices are placeholders, so flag_no_vig, closing_no_vig and price_clv are null; line CLV only.
-- line_clv: points the closing line moved toward the model's side (over: close - flag; under: flag - close).
-- price_clv: closing no-vig P(model side) - flag-time no-vig P(model side), same book (null when the line moved
-- books: read with same_line). clv_direction: by line move; on an unchanged line by price move (sportsbooks only).

-- Each dashboard view v_clv_* selects from a *_live view, until sql/014 points it at a stored table (re-run 014 after
-- this file). The *_live views compute per game: filter on game_id and only that game's rows are read.
drop materialized view if exists v_public_summary; -- sql/016 (built on v_clv_daily)
drop view if exists v_public_edge_results;
drop view if exists v_clv_by_book;
drop view if exists clv_by_book_live;
drop view if exists v_clv_by_market;
drop view if exists clv_by_market_live;
drop view if exists v_clv_daily;
drop view if exists clv_daily_live;
drop view if exists v_clv_props;
drop view if exists clv_props_live;
drop view if exists v_clv_offers;
drop view if exists clv_offers_live;
drop view if exists clv_closing_main;

-- each (game, book, market, player)'s main closing line, games that have tipped only
create view clv_closing_main as
select c.game_id, c.book, c.market, c.player_key, c.line, c.over_price, c.under_price, c.closing_source,
       c.snapshot_utc, c.minutes_before_tip, c.imp_o, c.imp_u
from (
  select l.*,
         row_number() over (partition by l.game_id, l.book, l.market, l.player_key
                            order by abs(coalesce(l.imp_o / (l.imp_o + l.imp_u), 0.5) - 0.5), l.line) as rn
  from (
    select p.game_id, p.book, p.market, p.player_key, p.line, p.over_price, p.under_price, p.closing_source,
           p.snapshot_utc, p.minutes_before_tip,
           case when p.over_price is null then null when p.over_price < 0 then -p.over_price / (100.0 - p.over_price)
                else 100.0 / (p.over_price + 100.0) end as imp_o,
           case when p.under_price is null then null when p.under_price < 0 then -p.under_price / (100.0 - p.under_price)
                else 100.0 / (p.under_price + 100.0) end as imp_u
    from prop_closing_lines p
    where p.player_key is not null and p.tip_utc <= now()
  ) l
) c
where c.rn = 1;

-- ---------------------------------------------------------------- per book offer (By Book table)
create view clv_offers_live as
with f as (
  select f.*, g.season_type, f.book in ('prizepicks', 'underdog') as is_dfs
  from v_edge_flags f
  join games g on g.game_id = f.game_id
  where f.version = 'morning' and g.season_type in ('regular', 'playin', 'playoffs')
    -- v2 dates: every flag on the board counts (edge tier + best plays; user 2026-11-18, was best plays only)
),
j as (
  select f.*,
         c.line                                                                    as c_line,
         case f.model_side when 'over' then c.over_price else c.under_price end    as c_price,
         case when f.is_dfs or c.imp_o is null or c.imp_u is null then null
              when f.model_side = 'over' then c.imp_o / (c.imp_o + c.imp_u) else c.imp_u / (c.imp_o + c.imp_u) end as c_no_vig,
         c.closing_source                                                          as c_source,
         c.snapshot_utc                                                            as c_snapshot,
         c.minutes_before_tip                                                      as c_minutes,
         case when f.is_dfs then null else f.flag_no_vig end                       as f_no_vig
  from f
  left join clv_closing_main c on c.game_id = f.game_id and c.book = f.book and c.market = f.market
                              and c.player_key = f.player_key
),
k as (
  select j.*,
         case when j.c_line is null then null when j.model_side = 'over' then j.c_line - j.flag_line
              else j.flag_line - j.c_line end                                      as l_clv,
         j.c_no_vig - j.f_no_vig                                                   as p_clv
  from j
)
select
  game_date, game_id, tip_utc, tip_utc <= now() as started, matchup, season_type, player_key, player_name, market, stat,
  book, is_dfs, flagged_at, line_fetched_at, edge_type, model_side, edge_bucket, edge_ratio, prob_edge, projection,
  confidence, p_play,
  flag_line, flag_price, round(f_no_vig::numeric, 3)                               as flag_no_vig,
  c_line                                                                           as closing_line,
  c_price                                                                          as closing_price,
  round(c_no_vig::numeric, 3)                                                      as closing_no_vig,
  c_source                                                                         as closing_source,
  c_snapshot                                                                       as closing_snapshot_utc,
  c_minutes                                                                        as closing_minutes_before_tip,
  c_line is not null                                                               as has_closing,
  c_line = flag_line                                                               as same_line,
  l_clv                                                                            as line_clv,
  round(p_clv::numeric, 3)                                                         as price_clv,
  case when c_line is null then 'no closing line'
       when l_clv > 0 then 'toward model' when l_clv < 0 then 'away from model'
       when p_clv > 0 then 'toward model' when p_clv < 0 then 'away from model'
       else 'no move' end                                                          as clv_direction
from k;
create view v_clv_offers as select * from clv_offers_live;

-- ---------------------------------------------------------------- once per prop (tiles, charts, By Market)
-- One row per player + game + market + side. Flag-time offer = the best offer, as in prop_edges_grouped (sql/012):
-- a sportsbook before PrizePicks / Underdog (DFS-only props still count), then lowest line for OVER / highest for
-- UNDER, then the better price, then book name. CLV vs that book's own close. If that book dropped the line before
-- close: the MEDIAN main closing line across sportsbooks (no PrizePicks / Underdog) for the player + game + market,
-- closing_source = 'consensus_fallback', line CLV only (prices null).
create view clv_props_live as
with o as (   -- v_clv_offers: the stored offers once sql/014 is applied (refreshed before the props)
  select * from v_clv_offers
),
w as (
  select o.*,
         count(*) over k               as book_count,
         bool_or(not o.is_dfs) over k  as has_book
  from o
  window k as (partition by o.game_id, o.player_key, o.market, o.model_side)
),
r as (
  select w.*,
         row_number() over (
           partition by w.game_id, w.player_key, w.market, w.model_side
           order by (w.is_dfs and w.has_book),
                    case w.model_side when 'under' then -w.flag_line else w.flag_line end,
                    case when w.flag_price is null then null when w.flag_price < 0 then 1 + 100.0 / (-w.flag_price)
                         else 1 + w.flag_price / 100.0 end desc nulls last,
                    w.book) as rn
  from w
),
cons as (
  select game_id, player_key, market, percentile_cont(0.5) within group (order by line) as med_line, count(*) as n_books
  from clv_closing_main
  where book not in ('prizepicks', 'underdog', 'fliff')
  group by game_id, player_key, market
),
p as (
  select r.*,
         r.closing_line is null and c.med_line is not null                         as fb,
         c.med_line, c.n_books
  from r
  left join cons c on c.game_id = r.game_id and c.player_key = r.player_key and c.market = r.market
  where r.rn = 1
),
q as (
  select p.*,
         case when p.fb then p.med_line else p.closing_line end                     as c_line
  from p
),
z as (
  select q.*,
         case when q.c_line is null then null when q.model_side = 'over' then q.c_line - q.flag_line
              else q.flag_line - q.c_line end                                       as l_clv
  from q
)
select
  game_date, game_id, tip_utc, started, matchup, season_type, player_key, player_name, market, stat, model_side,
  book, is_dfs, book_count, flagged_at, line_fetched_at, edge_type, edge_bucket, edge_ratio, prob_edge, projection,
  confidence, p_play, flag_line, flag_price, flag_no_vig,
  c_line                                                                           as closing_line,
  case when fb then null else closing_price end                                    as closing_price,
  case when fb then null else closing_no_vig end                                   as closing_no_vig,
  case when fb then 'consensus_fallback' else closing_source end                   as closing_source,
  case when fb then null else closing_snapshot_utc end                             as closing_snapshot_utc,
  case when fb then null else closing_minutes_before_tip end                       as closing_minutes_before_tip,
  case when fb then n_books end                                                    as consensus_books,
  c_line is not null                                                               as has_closing,
  c_line = flag_line                                                               as same_line,
  l_clv                                                                            as line_clv,
  case when fb then null else price_clv end                                        as price_clv,
  case when c_line is null then 'no closing line'
       when l_clv > 0 then 'toward model' when l_clv < 0 then 'away from model'
       when not fb and price_clv > 0 then 'toward model' when not fb and price_clv < 0 then 'away from model'
       else 'no move' end                                                          as clv_direction
from z;
create view v_clv_props as select * from clv_props_live;

-- ---------------------------------------------------------------- aggregates (PostgREST returns <= 1000 rows)
-- Per date so the page can filter a date range and add up: sum counts; average = *_sum / *_n.
create view clv_daily_live as
select game_date,
       count(*)                                                         as props,
       count(*) filter (where has_closing)                              as with_closing,
       count(*) filter (where clv_direction = 'toward model')           as toward_model,
       count(*) filter (where clv_direction = 'away from model')        as away_from_model,
       count(*) filter (where clv_direction = 'no move')                as no_move,
       count(*) filter (where closing_source = 'consensus_fallback')    as consensus_fallback,
       sum(line_clv)                                                    as line_clv_sum,
       count(line_clv)                                                  as line_clv_n,
       round(avg(line_clv)::numeric, 3)                                 as avg_line_clv,
       sum(price_clv)                                                   as price_clv_sum,
       count(price_clv)                                                 as price_clv_n,
       round(avg(price_clv)::numeric, 3)                                as avg_price_clv
from v_clv_props
group by game_date;
create view v_clv_daily as select * from clv_daily_live;

create view clv_by_market_live as
select game_date, market, stat,
       count(*)                                                         as props,
       count(*) filter (where has_closing)                              as with_closing,
       count(*) filter (where clv_direction = 'toward model')           as toward_model,
       count(*) filter (where clv_direction = 'away from model')        as away_from_model,
       count(*) filter (where clv_direction = 'no move')                as no_move,
       count(*) filter (where closing_source = 'consensus_fallback')    as consensus_fallback,
       sum(line_clv)                                                    as line_clv_sum,
       count(line_clv)                                                  as line_clv_n,
       round(avg(line_clv)::numeric, 3)                                 as avg_line_clv,
       sum(price_clv)                                                   as price_clv_sum,
       count(price_clv)                                                 as price_clv_n,
       round(avg(price_clv)::numeric, 3)                                as avg_price_clv
from v_clv_props
group by game_date, market, stat;
create view v_clv_by_market as select * from clv_by_market_live;

create view clv_by_book_live as
select game_date, book, is_dfs,
       count(*)                                                         as offers,
       count(*) filter (where has_closing)                              as with_closing,
       count(*) filter (where clv_direction = 'toward model')           as toward_model,
       count(*) filter (where clv_direction = 'away from model')        as away_from_model,
       count(*) filter (where clv_direction = 'no move')                as no_move,
       sum(line_clv)                                                    as line_clv_sum,
       count(line_clv)                                                  as line_clv_n,
       round(avg(line_clv)::numeric, 3)                                 as avg_line_clv,
       sum(price_clv)                                                   as price_clv_sum,
       count(price_clv)                                                 as price_clv_n,
       round(avg(price_clv)::numeric, 3)                                as avg_price_clv
from v_clv_offers
group by game_date, book, is_dfs;
create view v_clv_by_book as select * from clv_by_book_live;

revoke all on clv_closing_main, clv_offers_live, clv_props_live, clv_daily_live, clv_by_market_live, clv_by_book_live
  from anon, authenticated;
grant select on v_clv_offers, v_clv_props, v_clv_daily, v_clv_by_market, v_clv_by_book to anon;
