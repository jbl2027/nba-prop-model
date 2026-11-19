-- 044: CLV for PrizePicks / Underdog picks from the sportsbook consensus (2026-11-18, user: a PrizePicks under 3.5 we
-- took at -119 turned into a goblin while every sportsbook's under 3.5 got shorter, and we scored it "no move").
-- PrizePicks has no real prices, so until now a DFS pick only had line CLV. sql/015 now grades it:
--   1. else PrizePicks' own main line moved off ours by close -> line CLV, as before;
--   2. (first, user 2026-11-18 evening: "was our -119 worth it at the close?") the CLOSING sportsbook consensus at our
--      line (every sportsbook with that line at close, two-sided, not suspended): no-vig P(our side) minus the -119
--      break-even 54.34% -> price_clv ('consensus', line_clv 0);
--   3. else PrizePicks' goblin / demon on our line (latest alternate row before tip; PropLine's dfs_odds_type is the
--      OVER side's: over demon = under goblin = the market moved to the under) -> price_clv +-0.001 ('pp_variant').
-- Also when PrizePicks has no closing line at all (pulled the standard line), 2-3 still grade it (line_clv 0).
-- Edge rule v2 dates only (the old model's history is unchanged).
--
-- Non-3PM alt lines are deleted a day after the game (sql/037). Before deleting, the trim now keeps each PrizePicks
-- alternate line's last pre-tip row in prop_alt_pp_last (small: one row per player / market / line / game), so 3 stays
-- gradable. Run order (SQL editor): this file, then 027's drops, 015, 016, 027, 032 (one combined file is provided).

create or replace function public.nv_side(p_over numeric, p_under numeric, p_side text)
returns double precision language sql immutable as $$
  select case when p_over is null or p_under is null then null else
    (case when p_side = 'over' then io else iu end) / (io + iu) end
  from (select case when p_over < 0 then -p_over / (100.0 - p_over) else 100.0 / (p_over + 100.0) end as io,
               case when p_under < 0 then -p_under / (100.0 - p_under) else 100.0 / (p_under + 100.0) end as iu) x
$$;

create table if not exists prop_alt_pp_last (
  game_id     text not null,
  player_key  text not null,
  market      text not null,
  line        double precision not null,
  variant     text,
  over_price  int,
  under_price int,
  fetched_at  timestamptz not null,
  primary key (game_id, player_key, market, line)
);
alter table prop_alt_pp_last enable row level security;
revoke all on prop_alt_pp_last from anon, authenticated;

create or replace function ops.alt_pp_keep(p_game_id text) returns bigint
language sql set search_path = public, ops, pg_catalog as $$
  with ins as (
    insert into prop_alt_pp_last (game_id, player_key, market, line, variant, over_price, under_price, fetched_at)
    select distinct on (a.player_key, a.market, a.line)
           a.game_id, a.player_key, a.market, a.line, a.variant, a.over_price, a.under_price, a.fetched_at
    from prop_alt_lines a join games g on g.game_id = a.game_id
    where a.game_id = p_game_id and a.book = 'prizepicks' and a.kind = 'alternate' and a.player_key is not null
      and a.market <> 'fg3m' and a.fetched_at < g.tip_utc
    order by a.player_key, a.market, a.line, a.fetched_at desc
    on conflict (game_id, player_key, market, line) do update
      set variant = excluded.variant, over_price = excluded.over_price, under_price = excluded.under_price,
          fetched_at = excluded.fetched_at
    returning 1)
  select count(*) from ins
$$;
revoke all on function ops.alt_pp_keep(text) from public, anon, authenticated;

create or replace function ops.alt_lines_trim(p_keep_days int default 1, p_max_games int default null)
returns text
language plpgsql
set search_path = public, ops, pg_catalog
as $$
declare
  g record;
  n bigint;
  total bigint := 0;
  games int := 0;
begin
  for g in
    select x.game_id
    from games x
    where x.game_date < (now() at time zone 'America/New_York')::date - p_keep_days
      and exists (select 1 from prop_alt_lines a where a.game_id = x.game_id and a.market <> 'fg3m')
    order by x.game_date
    limit p_max_games
  loop
    perform ops.alt_pp_keep(g.game_id);          -- sql/044: PrizePicks goblin / demon state, for DFS CLV
    delete from prop_alt_lines where game_id = g.game_id and market <> 'fg3m';
    get diagnostics n = row_count;
    total := total + n;
    games := games + 1;
  end loop;
  return format('deleted %s non-3PM alt-line rows from %s games', total, games);
end;
$$;
revoke all on function ops.alt_lines_trim(int, int) from public, anon, authenticated;

-- keep what is still there (games of the last two days)
select ops.alt_pp_keep(game_id) from games
where game_date >= date '2026-11-08' and game_date < (now() at time zone 'America/New_York')::date;
