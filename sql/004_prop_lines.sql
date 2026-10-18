-- Prop line collection (PropLine API, lines.yml). Run once in the Supabase SQL editor after 001-003.
-- Insert-only: the collector never updates or deletes prop_lines rows (inserts use ignore-duplicates).
-- Collection only: nothing here is used by the model; anon (dashboard) gets no access (003's revokes
-- and default privileges cover these tables; RLS is on with no policies).

-- One row per stored line state: a (game, book, market, player) main line whenever its line, prices or
-- suspension changed since that key's previous stored row, plus every line of a closing-window snapshot
-- (is_closing = true). Kept narrow (~180 bytes/row with its index): game details live in prop_events,
-- player names in prop_players, run details (run id, minutes to tip) in prop_snapshots (join on game_id +
-- fetched_at).
create table if not exists prop_lines (
  game_id            text not null,          -- ESPN event id (= games.game_id; details in prop_events)
  book               text not null,          -- draftkings | fanduel | betmgm | pinnacle | prizepicks | underdog
  market             text not null,          -- pts | reb | ast | fg3m | pra | pr | pa | ra
  propline_player_id text not null,          -- 'nba:<NBA person id>' as PropLine sends it (names: prop_players)
  player_key         text,                   -- our key (NBA id via the crosswalk, or 'e:<espn id>'); null = unmapped
  line               real not null,
  over_price         int,                    -- American odds; null if that side is not offered
  under_price        int,
  line_type          text not null,          -- always 'main' (alternates/milestones are not stored)
  suspended          boolean not null,
  suspended_at       timestamptz,            -- PropLine market suspended_at
  book_changed_at    timestamptz,            -- PropLine last_change_at (latest of the two sides)
  is_closing         boolean not null,       -- written in a closing snapshot (final 30 min before tip)
  fetched_at         timestamptz not null,
  primary key (game_id, book, market, propline_player_id, line, fetched_at)
);

-- PropLine players seen (names, our mapping). player_key null = unmapped: the unmapped log.
create table if not exists prop_players (
  propline_player_id text primary key,
  player_name        text,
  player_key         text,
  first_seen_utc     timestamptz not null,
  last_seen_utc      timestamptz not null
);

-- PropLine event id per ESPN game (events list is called at most once per ET date: saves quota).
create table if not exists prop_events (
  game_id           text primary key,         -- ESPN event id
  propline_event_id text not null,
  game_date         date not null,
  tip_utc           timestamptz not null,
  home              text not null,
  away              text not null,
  mapped_utc        timestamptz not null
);

-- Request counter per PropLine quota day (PropLine resets at 00:00 UTC). Hard cap enforced by the collector.
create table if not exists prop_api_usage (
  usage_date      date primary key,           -- UTC date
  requests        int not null,               -- requests we made
  cap             int not null,
  propline_used   int,                        -- PropLine's own x-daily-used header (last seen)
  cap_hit_utc     timestamptz,                -- first time the cap stopped a run that day
  events_called_utc timestamptz,              -- last PropLine events-list call (at most every 2 h)
  updated_utc     timestamptz not null
);

-- One row per collector run, and one per game snapshotted in it (closing-gap monitoring).
create table if not exists prop_runs (
  run_id          text primary key,
  et_date         date not null,
  started_utc     timestamptz not null,
  finished_utc    timestamptz,
  status          text not null,              -- ok | no_games | before_window | cap_reached | failed
  games_open      int,                        -- games not yet started
  requests        int,
  rows_inserted   int,
  rows_unchanged  int,
  unmapped        text,                       -- PropLine players we could not map (name|id; ...)
  detail          text
);
create table if not exists prop_snapshots (
  run_id            text not null,
  game_id           text not null,
  propline_event_id text,
  tip_utc           timestamptz not null,
  fetched_at        timestamptz not null,
  minutes_to_tip    real not null,
  is_closing        boolean not null,
  http_status       int,
  lines_seen        int,                      -- main lines in the response for our books/markets
  rows_inserted     int,
  primary key (run_id, game_id)
);

alter table prop_lines enable row level security;
alter table prop_players enable row level security;
alter table prop_events enable row level security;
alter table prop_api_usage enable row level security;
alter table prop_runs enable row level security;
alter table prop_snapshots enable row level security;
revoke all on prop_lines, prop_players, prop_events, prop_api_usage, prop_runs, prop_snapshots from anon, authenticated;

-- How close to tip each game's last pre-tip snapshot was (internal monitoring; not granted to anon).
create or replace view prop_closing_gap as
select s.game_id, s.tip_utc,
       max(s.fetched_at)                                     as last_snapshot_utc,
       round(min(s.minutes_to_tip)::numeric, 1)              as minutes_before_tip,
       min(s.minutes_to_tip) <= 30                           as in_final_30,
       count(*)                                              as snapshots
from prop_snapshots s
where s.fetched_at < s.tip_utc and s.http_status = 200
group by s.game_id, s.tip_utc;
revoke all on prop_closing_gap from anon, authenticated;

-- Closing lines: every line of each game's LAST closing snapshot before tip (one snapshot = one fetched_at
-- per game). Normally exactly one run lands in a game's final 30 min; if a delayed cron adds a second, this
-- view picks the last. A game with none shows up in prop_closing_gap (in_final_30 = false).
create or replace view prop_closing_lines as
select l.*, e.game_date, e.tip_utc, p.player_name
from prop_lines l
join prop_events e on e.game_id = l.game_id
join (select pl.game_id, max(pl.fetched_at) as fetched_at
      from prop_lines pl join prop_events pe on pe.game_id = pl.game_id
      where pl.is_closing and pl.fetched_at < pe.tip_utc group by pl.game_id) c
  on c.game_id = l.game_id and c.fetched_at = l.fetched_at
left join prop_players p on p.propline_player_id = l.propline_player_id;
revoke all on prop_closing_lines from anon, authenticated;
