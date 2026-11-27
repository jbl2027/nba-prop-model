-- Public daily props pages (theproppredictor.com/props and /props/<date>, 2026-11-02): tonight's top 10 model edges,
-- signed out, then graded on the same page the next morning. Run in the Supabase SQL editor after 015 / 016.
-- Re-run after 015 or 016 (they drop v_edge_results_props, which this builds on). Re-runnable.
--
-- v_public_daily_props  one row per pick: the 10 strongest MORNING edges of each game date (the calls that count on
--                       Edge Results: scope 'best', is_final), one per player, real sportsbooks only (no PrizePicks /
--                       Underdog placeholder prices), strength 1-4x (above 4x is usually news the model hasn't
--                       seen), P(play) >= 0.9, not low confidence, regular season / play-in / playoffs. Fixed once the
--                       morning run has flagged (the morning call never changes); result / actual / closing line fill
--                       in after the overnight grading. Materialized, refreshed every 15 min (pg_cron
--                       'nbaprops-public-daily-props'), so a page view is a cheap read.
-- v_public_prop_days    one row per date: picks, record, pending, first tip, when the picks were made (the /props
--                       archive and the sitemap).
-- ops.indexnow_tick()   pings IndexNow (Bing, Yandex, Seznam, Naver) with /props, today's page and yesterday's
--                       (now graded) page once per ET day, from 10:30 ET once today's picks exist; pg_cron every 15 min.
--                       The key is public by design: the site serves it at /e6ec6dfe85067d7449f869b6d258a2a8.txt.

drop view if exists v_public_props;      -- sql/061 (re-run 061 after this file)
drop view if exists v_public_prop_days;
drop materialized view if exists v_public_daily_props;

create materialized view v_public_daily_props as
with cfg as (select coalesce((select public_from from edge_rule_config where id = 1), date '2100-01-01') as public_from),
c as (
  select r.*, g.tip_utc,
         row_number() over (partition by r.game_date, r.player_key
                            order by coalesce(r.best_play, false) desc, r.edge_ratio desc nulls last, r.market)                     as per_player
  from v_edge_results_props r
  join games g on g.game_id = r.game_id
  where r.scope = 'best' and r.is_final
    -- v2 dates: any flag on the board; best plays rank first (user 2026-11-18)
    and r.book not in ('prizepicks', 'underdog')
    and r.edge_ratio >= 1 and r.edge_ratio <= 4
    and coalesce(r.p_play, 1) >= 0.9
    and coalesce(r.confidence, 'normal') <> 'low'
    and g.season_type in ('regular', 'playin', 'playoffs')
    and r.game_date >= (select public_from from cfg)   -- earlier dates: the picks we posted (archive, sql/043)
),
ranked as (
  select c.*, row_number() over (partition by c.game_date order by coalesce(c.best_play, false) desc, c.edge_ratio desc, c.player_name) as rank
  from c
  where c.per_player = 1
)
select game_date, rank::int as rank, game_id, tip_utc, matchup, player_name, market, stat, model_side as side, book,
       flag_line as line, flag_price as price, projection, round(edge_ratio::numeric, 2) as edge_ratio, flagged_at,
       result, actual, closing_line, line_clv, profit
from ranked
where rank <= 10
union all
select a.game_date, a.rank, a.game_id, a.tip_utc, a.matchup, a.player_name, a.market, a.stat, a.side, a.book, a.line, a.price,
       a.projection, a.edge_ratio, a.flagged_at,
       case when gr.played is null then 'pending' when not gr.played then 'void' when gr.dq_excluded then 'no result'
            when gr.actual = a.line then 'push'
            when (a.side = 'over' and gr.actual > a.line) or (a.side = 'under' and gr.actual < a.line) then 'win'
            else 'loss' end                                                                       as result,
       gr.actual, a.closing_line, a.line_clv,
       case when gr.played is null or gr.dq_excluded or not gr.played then null when gr.actual = a.line then 0.0
            when (a.side = 'over' and gr.actual > a.line) or (a.side = 'under' and gr.actual < a.line)
            then round((case when a.price < 0 then 100.0 / -a.price else a.price / 100.0 end)::numeric, 3)
            else -1.0 end                                                                         as profit
from public_daily_props_archive a
left join lateral (
  select g.played, g.dq_excluded,
         case a.market when 'pts' then g.act_pts when 'reb' then g.act_reb when 'ast' then g.act_ast
                       when 'fg3m' then g.act_fg3m when 'pra' then g.act_pra when 'pr' then g.act_pr
                       when 'pa' then g.act_pa when 'ra' then g.act_ra end as actual
  from grades g where g.game_id = a.game_id and g.player_key = a.player_key order by g.run_id limit 1
) gr on true
where a.game_date < (select public_from from cfg);

create unique index v_public_daily_props_key on v_public_daily_props (game_date, rank);   -- concurrent refresh

create view v_public_prop_days as
select game_date,
       count(*)                                       as picks,
       count(*) filter (where result = 'win')         as wins,
       count(*) filter (where result = 'loss')        as losses,
       count(*) filter (where result = 'push')        as pushes,
       count(*) filter (where result = 'pending')     as pending,
       min(tip_utc)                                   as first_tip,
       max(flagged_at)                                as published_at
from v_public_daily_props
group by game_date;

revoke all on v_public_daily_props, v_public_prop_days from anon, authenticated;
grant select on v_public_daily_props, v_public_prop_days to anon, authenticated;

select cron.schedule('nbaprops-public-daily-props', '*/15 * * * *',
                     'refresh materialized view concurrently v_public_daily_props');

-- ---------------------------------------------------------------- IndexNow (Bing etc.: new and updated pages)
create table if not exists ops.indexnow_pings (
  et_date     date primary key,
  pinged_utc  timestamptz not null,
  urls        text[] not null,
  request_id  bigint
);
alter table ops.indexnow_pings enable row level security;   -- no policies: only the owner (pg_cron job) uses it
revoke all on ops.indexnow_pings from public, anon, authenticated;

create or replace function ops.indexnow_tick(p_now timestamptz default now(), p_dry_run boolean default false)
returns text[]
language plpgsql
set search_path = ops, pg_catalog
as $$
declare
  et    timestamp := p_now at time zone 'America/New_York';
  d     date := et::date;
  site  text := 'https://theproppredictor.com';
  urls  text[];
  rid   bigint;
begin
  if et::time < time '10:30' or exists (select 1 from ops.indexnow_pings where et_date = d)
     or not exists (select 1 from public.v_public_daily_props where game_date = d) then
    return '{}';
  end if;
  urls := array[site || '/props', site || '/props/' || to_char(d, 'YYYY-MM-DD')];
  if exists (select 1 from public.v_public_daily_props where game_date = d - 1) then
    urls := urls || (site || '/props/' || to_char(d - 1, 'YYYY-MM-DD'));
  end if;
  if p_dry_run then
    return urls;
  end if;
  rid := net.http_post(
    url := 'https://api.indexnow.org/indexnow',
    body := jsonb_build_object('host', 'theproppredictor.com', 'key', 'e6ec6dfe85067d7449f869b6d258a2a8',
                               'keyLocation', site || '/e6ec6dfe85067d7449f869b6d258a2a8.txt', 'urlList', to_jsonb(urls)),
    headers := jsonb_build_object('Content-Type', 'application/json; charset=utf-8'),
    timeout_milliseconds := 10000);
  insert into ops.indexnow_pings values (d, p_now, urls, rid) on conflict do nothing;
  delete from ops.indexnow_pings where et_date < d - 60;
  return urls;
end;
$$;
revoke all on function ops.indexnow_tick(timestamptz, boolean) from public, anon, authenticated;

select cron.schedule('nbaprops-indexnow', '3,18,33,48 * * * *', 'select ops.indexnow_tick()');

-- Check:  select * from v_public_prop_days order by game_date desc limit 5;
--         select * from ops.indexnow_pings order by et_date desc;   (request_id -> net._http_response: 200/202 = ok)
