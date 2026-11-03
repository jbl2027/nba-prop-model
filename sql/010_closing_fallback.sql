-- Closing-line fallback. Run once in the Supabase SQL editor after 004/005 (and 007, which reads this view).
-- Replaces only prop_closing_lines (same 17 columns in the same order, so 007's views keep working; three columns
-- appended). Creates no tables and changes no other object.
--
-- A game normally has a closing snapshot (is_closing: a collector run in its final 30 min). If none landed
-- (cron skipped), the closing line falls back to the last pre-tip snapshot, once the game has tipped: each key's
-- rows at its latest fetched_at before tip (unchanged keys are not re-stored, so that is the line in force at the
-- game's last successful snapshot). A key pulled before that snapshot cannot be told apart and still shows.
--   closing_source      'closing' | 'last_snapshot'
--   snapshot_utc        the snapshot the line comes from (fallback: the game's last successful snapshot before tip)
--   minutes_before_tip  its age at tip, in minutes
-- The column list is explicit (not l.*): the live view was created before 005 added change_kind.

create or replace view prop_closing_lines as
with closing as not materialized (   -- inlined in both uses, so a game_id filter reaches prop_lines
  select pl.game_id, max(pl.fetched_at) as fetched_at
  from prop_lines pl join prop_events pe on pe.game_id = pl.game_id
  where pl.is_closing and pl.fetched_at < pe.tip_utc group by pl.game_id
),
snap as (
  select s.game_id, max(s.fetched_at) as last_at
  from prop_snapshots s where s.http_status = 200 and s.fetched_at < s.tip_utc group by s.game_id
),
fb as (
  select l.*, max(l.fetched_at) over (partition by l.game_id, l.book, l.market, l.propline_player_id) as key_last
  from prop_lines l join prop_events e on e.game_id = l.game_id
  where l.fetched_at < e.tip_utc and e.tip_utc <= now()
    and not exists (select 1 from closing c where c.game_id = l.game_id)
),
picked as (
  select l.game_id, l.book, l.market, l.propline_player_id, l.player_key, l.line, l.over_price, l.under_price,
         l.line_type, l.suspended, l.suspended_at, l.book_changed_at, l.is_closing, l.fetched_at,
         'closing' as closing_source, l.fetched_at as snapshot_utc
  from prop_lines l join closing c on c.game_id = l.game_id and c.fetched_at = l.fetched_at
  union all
  select f.game_id, f.book, f.market, f.propline_player_id, f.player_key, f.line, f.over_price, f.under_price,
         f.line_type, f.suspended, f.suspended_at, f.book_changed_at, f.is_closing, f.fetched_at,
         'last_snapshot', greatest(f.fetched_at, coalesce(s.last_at, f.fetched_at))
  from fb f left join snap s on s.game_id = f.game_id
  where f.fetched_at = f.key_last
)
select p.game_id, p.book, p.market, p.propline_player_id, p.player_key, p.line, p.over_price, p.under_price,
       p.line_type, p.suspended, p.suspended_at, p.book_changed_at, p.is_closing, p.fetched_at,
       e.game_date, e.tip_utc, pp.player_name,
       p.closing_source, p.snapshot_utc,
       round((extract(epoch from (e.tip_utc - p.snapshot_utc)) / 60)::numeric, 1) as minutes_before_tip
from picked p
join prop_events e on e.game_id = p.game_id
left join prop_players pp on pp.propline_player_id = p.propline_player_id;
revoke all on prop_closing_lines from anon, authenticated;
