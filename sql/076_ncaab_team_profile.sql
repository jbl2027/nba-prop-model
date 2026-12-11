-- 076: NCAAB team profiles (2026-12-10, user: Tools -> CBB -> "Rankings & Scouting Reports"; "when you click onto each
-- team you get the teams profile use all the data we already have"). The Power Rankings left the members' NCAAB board.
--
-- ncaab_team_profile(p_team_id) = one team's page in ONE call (jsonb), same building blocks as sql/060's matchup page:
--   team + conference (ESPN conference_id; the site names it), opponent-adjusted ratings with national + conference
--   ranks and the 7-day move, the daily rating trend, the four factors + 3-point game on both ends with Division I
--   percentiles, record / conference record / ATS (ESPN's DraftKings line) / home-away-neutral splits, record vs the top
--   50 and 100, every game this season (final + upcoming, links to the matchup page) and the conference table by rating.
-- No model lines, value flags or records of ours in it (those stay on the board / matchup page behind the paywall).
-- Security definer, signed-in members only (like ncaab_game_detail). Re-runnable. Needs 028, 049, 060.

create or replace function public.ncaab_team_profile(p_team_id text)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_catalog
as $$
declare
  v_season int;
  v_asof   date;
  v_conf   text;
  v_out    jsonb;
begin
  select max(season) into v_season from ncaab_team_ratings;
  select max(as_of) into v_asof from ncaab_team_ratings where season = v_season;
  select conference_id into v_conf from ncaab_teams where espn_team_id = p_team_id;
  if not exists (select 1 from ncaab_teams where espn_team_id = p_team_id) then
    return null;
  end if;

  with
  rt as (
    select r.as_of, r.team_id, r.adj_o, r.adj_d, r.tempo, r.net, r.wins, r.losses,
           rank() over (partition by r.as_of order by r.net desc) as net_rank,
           rank() over (partition by r.as_of order by r.adj_o desc) as o_rank,
           rank() over (partition by r.as_of order by r.adj_d asc) as d_rank,
           rank() over (partition by r.as_of order by r.tempo desc) as t_rank,
           count(*) over (partition by r.as_of) as n_teams
    from ncaab_team_ratings r where r.season = v_season
  ),
  cur as (select * from rt where as_of = v_asof),
  wk as (select * from rt where as_of = (select max(as_of) from rt where as_of <= v_asof - 7)),
  conf as (   -- the team's conference by rating, today
    select c.*, t.display_name, t.abbreviation, rank() over (order by c.net desc) as conf_rank, count(*) over () as conf_n
    from cur c join ncaab_teams t on t.espn_team_id = c.team_id
    where v_conf is not null and t.conference_id = v_conf
  ),
  -- ---------------------------------------------------------------- season box scores (final games)
  tg as (
    select gg.game_id, gg.game_date, gg.home_id, gg.neutral_site, gg.conference_game, t.team_id, t.opp_id,
           t.pts, t.fgm, t.fga, t.fg3m, t.fg3a, t.ftm, t.fta, t.oreb, t.dreb, t.tov,
           o.pts as o_pts, o.fgm as o_fgm, o.fga as o_fga, o.fg3m as o_fg3m, o.fg3a as o_fg3a, o.fta as o_fta,
           o.oreb as o_oreb, o.dreb as o_dreb, o.tov as o_tov
    from ncaab_games gg
    join ncaab_team_games t on t.game_id = gg.game_id
    join ncaab_team_games o on o.game_id = gg.game_id and o.team_id = t.opp_id
    where gg.season = v_season and gg.status = 'STATUS_FINAL'
  ),
  ff as (
    select team_id, count(*) as n,
           (sum(fgm) + 0.5 * sum(fg3m))::float / nullif(sum(fga), 0) as efg,
           sum(tov)::float / nullif(sum(fga) - sum(oreb) + sum(tov) + 0.475 * sum(fta), 0) as tov,
           sum(oreb)::float / nullif(sum(oreb) + sum(o_dreb), 0) as orb,
           sum(fta)::float / nullif(sum(fga), 0) as ftr,
           sum(fg3a)::float / nullif(sum(fga), 0) as tpar,
           sum(fg3m)::float / nullif(sum(fg3a), 0) as tp,
           sum(ftm)::float / nullif(sum(fta), 0) as ftp,
           (sum(o_fgm) + 0.5 * sum(o_fg3m))::float / nullif(sum(o_fga), 0) as d_efg,
           sum(o_tov)::float / nullif(sum(o_fga) - sum(o_oreb) + sum(o_tov) + 0.475 * sum(o_fta), 0) as d_tov,
           sum(dreb)::float / nullif(sum(dreb) + sum(o_oreb), 0) as d_drb,
           sum(o_fta)::float / nullif(sum(o_fga), 0) as d_ftr,
           sum(o_fg3a)::float / nullif(sum(o_fga), 0) as d_tpar,
           sum(o_fg3m)::float / nullif(sum(o_fg3a), 0) as d_tp,
           avg(pts) as ppg, avg(o_pts) as opp_ppg
    from tg where team_id in (select team_id from cur)
    group by team_id
  ),
  ffp as (   -- percentile 0-100 where 100 = best in Division I on that measure (sql/060's directions)
    select ff.*,
           100 * percent_rank() over (order by efg) as efg_p,
           100 * percent_rank() over (order by tov desc) as tov_p,
           100 * percent_rank() over (order by orb) as orb_p,
           100 * percent_rank() over (order by ftr) as ftr_p,
           100 * percent_rank() over (order by tpar) as tpar_p,
           100 * percent_rank() over (order by tp) as tp_p,
           100 * percent_rank() over (order by ftp) as ftp_p,
           100 * percent_rank() over (order by d_efg desc) as d_efg_p,
           100 * percent_rank() over (order by d_tov) as d_tov_p,
           100 * percent_rank() over (order by d_drb) as d_drb_p,
           100 * percent_rank() over (order by d_ftr desc) as d_ftr_p,
           100 * percent_rank() over (order by d_tpar desc) as d_tpar_p,
           100 * percent_rank() over (order by d_tp desc) as d_tp_p,
           100 * percent_rank() over (order by ppg) as ppg_p,
           100 * percent_rank() over (order by opp_ppg desc) as opp_ppg_p
    from ff
  ),
  -- ---------------------------------------------------------------- this team's games: finals with ESPN's DraftKings line
  res as (
    select tg.game_id, tg.game_date, tg.opp_id, tg.pts, tg.o_pts, tg.conference_game,
           case when tg.neutral_site then 'neutral' when tg.team_id = tg.home_id then 'home' else 'away' end as site,
           case when tg.team_id = tg.home_id then h.spread_home else -h.spread_home end as spread
    from tg
    left join lateral (select spread_home from ncaab_lines_hist lh
                       where lh.game_id = tg.game_id and lh.provider ilike 'draft%' and lh.spread_home is not null
                       limit 1) h on true
    where tg.team_id = p_team_id
  ),
  res2 as (
    select r.*, r.pts - r.o_pts as margin, o.net_rank as opp_rank,
           case when r.spread is null then null
                when r.pts - r.o_pts + r.spread > 0 then 'W' when r.pts - r.o_pts + r.spread < 0 then 'L' else 'P' end as ats
    from res r left join cur o on o.team_id = r.opp_id
  ),
  upc as (    -- games not final yet this season (scheduled / in progress / postponed)
    select gg.game_id, gg.game_date, gg.tip_utc, gg.status, gg.conference_game,
           case when gg.home_id = p_team_id then gg.away_id else gg.home_id end as opp_id,
           case when gg.neutral_site then 'neutral' when gg.home_id = p_team_id then 'home' else 'away' end as site
    from ncaab_games gg
    where gg.season = v_season and (gg.home_id = p_team_id or gg.away_id = p_team_id)
      and coalesce(gg.status, '') <> 'STATUS_FINAL' and gg.game_date >= (now() at time zone 'America/New_York')::date - 1
  )
  select jsonb_build_object(
    'team', (select jsonb_build_object('id', t.espn_team_id, 'name', t.display_name, 'school', t.location, 'mascot', t.name,
                                       'abbr', t.abbreviation, 'conference_id', t.conference_id)
             from ncaab_teams t where t.espn_team_id = p_team_id),
    'season', v_season,
    'rating', (select jsonb_build_object('adj_o', round(r.adj_o::numeric, 1), 'adj_d', round(r.adj_d::numeric, 1),
                        'tempo', round(r.tempo::numeric, 1), 'net', round(r.net::numeric, 1),
                        'net_rank', r.net_rank, 'o_rank', r.o_rank, 'd_rank', r.d_rank, 't_rank', r.t_rank,
                        'n_teams', r.n_teams, 'd1_wins', r.wins, 'd1_losses', r.losses, 'as_of', r.as_of,
                        'rank_7d', (select w.net_rank from wk w where w.team_id = r.team_id),
                        'net_7d', (select round(w.net::numeric, 1) from wk w where w.team_id = r.team_id),
                        'conf_rank', (select c.conf_rank from conf c where c.team_id = r.team_id),
                        'conf_n', (select c.conf_n from conf c where c.team_id = r.team_id))
               from cur r where r.team_id = p_team_id),
    'trend', (select coalesce(jsonb_agg(jsonb_build_object('d', r.as_of, 'net', round(r.net::numeric, 1), 'rank', r.net_rank,
                                        'o', round(r.adj_o::numeric, 1), 'dd', round(r.adj_d::numeric, 1)) order by r.as_of), '[]'::jsonb)
              from rt r where r.team_id = p_team_id),
    'factors', (select jsonb_build_object('games', f.n,
                        'ppg', jsonb_build_array(round(f.ppg::numeric, 1), round(f.ppg_p::numeric)),
                        'opp_ppg', jsonb_build_array(round(f.opp_ppg::numeric, 1), round(f.opp_ppg_p::numeric)),
                        'ftp', jsonb_build_array(round(f.ftp::numeric, 3), round(f.ftp_p::numeric)),
                        'off', jsonb_build_object(
                          'efg', jsonb_build_array(round(f.efg::numeric, 3), round(f.efg_p::numeric)),
                          'tov', jsonb_build_array(round(f.tov::numeric, 3), round(f.tov_p::numeric)),
                          'orb', jsonb_build_array(round(f.orb::numeric, 3), round(f.orb_p::numeric)),
                          'ftr', jsonb_build_array(round(f.ftr::numeric, 3), round(f.ftr_p::numeric)),
                          'tpar', jsonb_build_array(round(f.tpar::numeric, 3), round(f.tpar_p::numeric)),
                          'tp', jsonb_build_array(round(f.tp::numeric, 3), round(f.tp_p::numeric))),
                        'def', jsonb_build_object(
                          'efg', jsonb_build_array(round(f.d_efg::numeric, 3), round(f.d_efg_p::numeric)),
                          'tov', jsonb_build_array(round(f.d_tov::numeric, 3), round(f.d_tov_p::numeric)),
                          'orb', jsonb_build_array(round(f.d_drb::numeric, 3), round(f.d_drb_p::numeric)),
                          'ftr', jsonb_build_array(round(f.d_ftr::numeric, 3), round(f.d_ftr_p::numeric)),
                          'tpar', jsonb_build_array(round(f.d_tpar::numeric, 3), round(f.d_tpar_p::numeric)),
                          'tp', jsonb_build_array(round(f.d_tp::numeric, 3), round(f.d_tp_p::numeric))))
                from ffp f where f.team_id = p_team_id),
    'record', (select jsonb_build_object(
                        'w', count(*) filter (where margin > 0), 'l', count(*) filter (where margin < 0),
                        'conf_w', count(*) filter (where margin > 0 and conference_game), 'conf_l', count(*) filter (where margin < 0 and conference_game),
                        'ats_w', count(*) filter (where ats = 'W'), 'ats_l', count(*) filter (where ats = 'L'),
                        'ats_p', count(*) filter (where ats = 'P'),
                        'top50_w', count(*) filter (where margin > 0 and opp_rank <= 50), 'top50_l', count(*) filter (where margin < 0 and opp_rank <= 50),
                        'top100_w', count(*) filter (where margin > 0 and opp_rank <= 100), 'top100_l', count(*) filter (where margin < 0 and opp_rank <= 100),
                        'margin', round(avg(margin)::numeric, 1),
                        'splits', (select coalesce(jsonb_object_agg(s.site, jsonb_build_object('w', s.w, 'l', s.l, 'margin', s.m)), '{}'::jsonb)
                                   from (select site, count(*) filter (where margin > 0) as w, count(*) filter (where margin < 0) as l,
                                                round(avg(margin)::numeric, 1) as m
                                         from res2 group by site) s))
               from res2),
    'games', (select coalesce(jsonb_agg(x order by x->>'date', x->>'tip'), '[]'::jsonb) from (
                select jsonb_build_object('date', z.game_date, 'game_id', z.game_id, 'opp_id', z.opp_id, 'opp', ot.display_name,
                         'opp_abbr', ot.abbreviation, 'opp_rank', z.opp_rank, 'site', z.site, 'conf', z.conference_game,
                         'pts', z.pts, 'opp_pts', z.o_pts, 'spread', z.spread, 'ats', z.ats, 'final', true) as x
                from res2 z left join ncaab_teams ot on ot.espn_team_id = z.opp_id
                union all
                select jsonb_build_object('date', u.game_date, 'tip', u.tip_utc, 'game_id', u.game_id, 'opp_id', u.opp_id,
                         'opp', ot.display_name, 'opp_abbr', ot.abbreviation, 'opp_rank', o.net_rank, 'site', u.site,
                         'conf', u.conference_game, 'status', u.status, 'final', false)
                from upc u left join ncaab_teams ot on ot.espn_team_id = u.opp_id left join cur o on o.team_id = u.opp_id
              ) q),
    'conference', (select coalesce(jsonb_agg(jsonb_build_object('id', c.team_id, 'name', c.display_name, 'abbr', c.abbreviation,
                                  'conf_rank', c.conf_rank, 'rank', c.net_rank, 'net', round(c.net::numeric, 1),
                                  'adj_o', round(c.adj_o::numeric, 1), 'adj_d', round(c.adj_d::numeric, 1),
                                  'w', c.wins, 'l', c.losses) order by c.conf_rank, c.display_name), '[]'::jsonb)
                   from conf c)
  ) into v_out;
  return v_out;
end
$$;

revoke all on function public.ncaab_team_profile(text) from public, anon;
grant execute on function public.ncaab_team_profile(text) to authenticated, service_role;

-- Rankings list for the tool (members): v_public_ncaab_ratings + conference, conference rank and the 7-day rank move.
create or replace view public.v_ncaab_rankings_m as
with last as (select max(season) as season, max(as_of) as as_of from ncaab_team_ratings
              where season = (select max(season) from ncaab_team_ratings)),
wk as (
  select r.team_id, rank() over (order by r.net desc) as rank_7d
  from ncaab_team_ratings r, last
  where r.season = last.season
    and r.as_of = (select max(x.as_of) from ncaab_team_ratings x where x.season = last.season and x.as_of <= last.as_of - 7)
)
select v.rank, v.team_id, v.team, v.abbr, v.adj_o, v.adj_d, v.net, v.tempo, v.wins, v.losses, v.games, v.as_of,
       t.conference_id,
       case when t.conference_id is null then null
            else rank() over (partition by t.conference_id order by v.net desc) end as conf_rank,
       wk.rank_7d
from v_public_ncaab_ratings v
left join ncaab_teams t on t.espn_team_id = v.team_id
left join wk on wk.team_id = v.team_id;
revoke all on public.v_ncaab_rankings_m from public, anon;
grant select on public.v_ncaab_rankings_m to authenticated, service_role;

-- Check: select jsonb_pretty(ncaab_team_profile('356'));   -- Illinois
--        select * from v_ncaab_rankings_m order by rank limit 10;
