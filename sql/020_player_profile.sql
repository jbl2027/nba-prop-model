-- Player profile (the page a player name opens from Today / Edges / Edge Results), for every signed-in user.
-- Run in the Supabase SQL editor after 018. Re-runnable. Signed-in users only (authenticated); anon gets nothing.
--
-- Two functions, called with one player_key (our key: NBA id, or 'e:<espn id>'), so each call reads only that
-- player's rows (PostgREST: POST /rest/v1/rpc/<name>, supabase-js: supabase.rpc(name, args)):
--   player_info(p_player_key)              one row: name, current team (latest roster), position, jersey, height,
--                                          weight, age, draft, ids for the headshot (nba_player_id / espn_player_id).
--   player_game_log(p_player_key, p_since) one row per final game since p_since (default 450 days: this season and
--                                          last), newest first. Box score (DNPs kept, played = false), team result,
--                                          our projection for that game (the last live version before tip), and the
--                                          game's line per market (line_*: each book's last line before tip, the
--                                          middle book line of the sportsbooks, else of PrizePicks / Underdog;
--                                          null when we have none: lines are collected from 2026-10-20).
--                                          Preseason and games failing the data-quality gate are left out.
-- They run as their owner (like the dashboard views), so they read the raw tables; only these columns come out.
-- Today's projection and lines come from the existing views (v_projections_latest, prop_edges_grouped).

create index if not exists projections_player on projections (player_key, game_id);
create index if not exists prop_lines_player on prop_lines (player_key, game_id);

drop function if exists public.player_info(text);
create function public.player_info(p_player_key text)
returns table (
  player_key text, player_name text, nba_player_id bigint, espn_player_id text, team text, "position" text, jersey text,
  height_in numeric, weight_lb numeric, birthdate date, age int, draft_year int, draft_round int, draft_number int,
  roster_date date, last_game_date date
)
language sql
stable
security definer
set search_path = public
as $$
  with k as (
    select case when p_player_key ~ '^[0-9]+$' then p_player_key::bigint end as nba,
           case when p_player_key like 'e:%' then substr(p_player_key, 3) end  as espn
  ),
  pg as (   -- latest box-score row: name / ESPN id fallback
    select p.player_name, p.espn_player_id, p.team, g.game_date
    from player_games p join games g on g.game_id = p.game_id, k
    where (k.nba is not null and p.nba_player_id = k.nba) or (k.espn is not null and p.espn_player_id = k.espn)
    order by g.game_date desc limit 1
  ),
  r as (    -- latest roster snapshot: current team, position, jersey
    select r.player_name, r.espn_player_id, r.team, r.position, r.jersey, r.snapshot_date
    from rosters r, k
    where (k.nba is not null and r.nba_player_id = k.nba) or (k.espn is not null and r.espn_player_id = k.espn)
    order by r.snapshot_date desc, r.fetched_at_utc desc limit 1
  )
  select p_player_key,
         coalesce(r.player_name, pl.player_name, pg.player_name),
         k.nba,
         coalesce(r.espn_player_id, pl.espn_player_id::text, pg.espn_player_id, k.espn),
         coalesce(r.team, pg.team),
         coalesce(r.position, pl.position),
         r.jersey,
         pl.height_in::numeric, pl.weight_lb::numeric, pl.birthdate::date,
         extract(year from age(current_date, pl.birthdate::date))::int,
         pl.draft_year::int, pl.draft_round::int, pl.draft_number::int,
         r.snapshot_date, pg.game_date
  from k
  left join players pl on pl.nba_player_id = k.nba
  left join r on true
  left join pg on true
  where r.player_name is not null or pl.player_name is not null or pg.player_name is not null
$$;

drop function if exists public.player_game_log(text, date);
create function public.player_game_log(p_player_key text, p_since date default current_date - 450)
returns table (
  game_date date, game_id text, season text, season_type text, team text, opponent text, home_away text,
  team_score int, opp_score int, result text, starter boolean, played boolean, dnp_reason text,
  min numeric, pts numeric, reb numeric, ast numeric, fg3m numeric, stl numeric, blk numeric, tov numeric,
  pra numeric, pr numeric, pa numeric, ra numeric, fgm numeric, fga numeric, fg3a numeric, ftm numeric, fta numeric,
  proj_version text, proj_min numeric, proj_pts numeric, proj_reb numeric, proj_ast numeric, proj_fg3m numeric,
  proj_pra numeric, proj_pr numeric, proj_pa numeric, proj_ra numeric,
  line_pts numeric, line_reb numeric, line_ast numeric, line_fg3m numeric, line_pra numeric, line_pr numeric,
  line_pa numeric, line_ra numeric
)
language sql
stable
security definer
set search_path = public
as $$
  with k as (
    select case when p_player_key ~ '^[0-9]+$' then p_player_key::bigint end as nba,
           case when p_player_key like 'e:%' then substr(p_player_key, 3) end  as espn
  ),
  pg as (
    select p.*, g.season, g.season_type, g.game_date, g.tip_utc, g.home, g.away, g.home_score, g.away_score
    from player_games p join games g on g.game_id = p.game_id, k
    where ((k.nba is not null and p.nba_player_id = k.nba) or (k.espn is not null and p.espn_player_id = k.espn))
      and g.game_date >= p_since and g.home_score is not null and g.season_type <> 'preseason' and not p.dq_flag
  ),
  pr as (   -- the last live projection made before tip (what v_results grades)
    select distinct on (x.game_id) x.game_id, x.mode, x.proj_min, x.proj_pts, x.proj_reb, x.proj_ast, x.proj_fg3m,
           x.proj_pra, x.proj_pr, x.proj_pa, x.proj_ra
    from projections x join pg on pg.game_id = x.game_id
    where x.player_key = p_player_key and x.run_kind = 'live' and x.asof_utc < x.tip_utc
    order by x.game_id, x.asof_utc desc
  ),
  ln as (   -- each book's last stored line before tip (rows are stored on change, so this is the line in force)
    select l.game_id, l.market, l.book, l.line, l.suspended,
           row_number() over (partition by l.game_id, l.book, l.market order by l.fetched_at desc) as rn
    from prop_lines l join pg on pg.game_id = l.game_id
    where l.player_key = p_player_key and l.fetched_at < pg.tip_utc
  ),
  lm as (
    select game_id, market,
           coalesce(percentile_disc(0.5) within group (order by line) filter (where book not in ('prizepicks', 'underdog')),
                    percentile_disc(0.5) within group (order by line)) as line
    from ln where rn = 1 and not coalesce(suspended, false)
    group by game_id, market
  ),
  lp as (
    select game_id,
           max(line) filter (where market = 'pts')  as line_pts,  max(line) filter (where market = 'reb') as line_reb,
           max(line) filter (where market = 'ast')  as line_ast,  max(line) filter (where market = 'fg3m') as line_fg3m,
           max(line) filter (where market = 'pra')  as line_pra,  max(line) filter (where market = 'pr') as line_pr,
           max(line) filter (where market = 'pa')   as line_pa,   max(line) filter (where market = 'ra') as line_ra
    from lm group by game_id
  )
  select pg.game_date, pg.game_id, pg.season, pg.season_type, pg.team,
         case when pg.team = pg.home then pg.away else pg.home end,
         case when pg.team = pg.home then 'home' else 'away' end,
         (case when pg.team = pg.home then pg.home_score else pg.away_score end)::int,
         (case when pg.team = pg.home then pg.away_score else pg.home_score end)::int,
         case when (case when pg.team = pg.home then pg.home_score - pg.away_score else pg.away_score - pg.home_score end) > 0
              then 'W' else 'L' end,
         pg.starter,
         not coalesce(pg.did_not_play, false) and coalesce(pg.min, 0) > 0,
         pg.dnp_reason,
         pg.min::numeric, pg.pts::numeric, (pg.oreb + pg.dreb)::numeric, pg.ast::numeric, pg.fg3m::numeric,
         pg.stl::numeric, pg.blk::numeric, pg.tov::numeric,
         (pg.pts + pg.oreb + pg.dreb + pg.ast)::numeric, (pg.pts + pg.oreb + pg.dreb)::numeric,
         (pg.pts + pg.ast)::numeric, (pg.oreb + pg.dreb + pg.ast)::numeric,
         (pg.fg2m + pg.fg3m)::numeric, (pg.fg2a + pg.fg3a)::numeric, pg.fg3a::numeric, pg.ftm::numeric, pg.fta::numeric,
         case pr.mode when 'pretip' then 'pre-tip' else pr.mode end,
         round(pr.proj_min::numeric, 1), round(pr.proj_pts::numeric, 1), round(pr.proj_reb::numeric, 1),
         round(pr.proj_ast::numeric, 1), round(pr.proj_fg3m::numeric, 2), round(pr.proj_pra::numeric, 1),
         round(pr.proj_pr::numeric, 1), round(pr.proj_pa::numeric, 1), round(pr.proj_ra::numeric, 1),
         lp.line_pts, lp.line_reb, lp.line_ast, lp.line_fg3m, lp.line_pra, lp.line_pr, lp.line_pa, lp.line_ra
  from pg
  left join pr on pr.game_id = pg.game_id
  left join lp on lp.game_id = pg.game_id
  order by pg.game_date desc
$$;

revoke all on function public.player_info(text) from public, anon;
revoke all on function public.player_game_log(text, date) from public, anon;
grant execute on function public.player_info(text) to authenticated, service_role;
grant execute on function public.player_game_log(text, date) to authenticated, service_role;
-- The profile's tonight section and the player search read v_projections_latest: signed-in users (anon stays revoked, 016).
grant select on v_projections_latest to authenticated;
