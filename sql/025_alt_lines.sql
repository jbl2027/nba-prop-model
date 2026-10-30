-- Alt lines (2026-10-30, Supabase Pro): sportsbook milestones ("10+ Assists" = over 9.5) and alternate over/under lines
-- (PrizePicks goblin/demon; Novig 10-29/30 only, deleted), from the same PropLine request as the main lines (no extra quota). Collection
-- only, change-only like prop_lines (nbaprops/lines.py parse_alt_odds). Used by the alt-line parlay content
-- (nbaprops/content/parlay.py); later, M8 calibration. Not read by any dashboard view.
-- Also: the content shortlist carries the proposed alt parlay for the morning agent. Run once; re-runnable.

create table if not exists public.prop_alt_lines (
  game_id            text not null,
  book               text not null,
  market             text not null,          -- pts | reb | ast | fg3m | pra | pr | pa | ra
  kind               text not null check (kind in ('milestone', 'alternate')),
  variant            text,                   -- PrizePicks dfs_odds_type: goblin | demon
  propline_player_id text not null,
  player_key         text,
  line               real not null,          -- milestone N+ is stored as N - 0.5 (over only)
  over_price         int,
  under_price        int,                    -- null for milestones
  suspended          boolean not null,
  book_changed_at    timestamptz,
  is_closing         boolean not null,       -- fetched in a game's final 30 min (rows are still change-only)
  change_kind        text,                   -- opening | line | price | suspension | unchanged (sql/005 meaning)
  fetched_at         timestamptz not null,
  primary key (game_id, book, market, propline_player_id, kind, line, fetched_at)
);
alter table public.prop_alt_lines enable row level security;
revoke all on public.prop_alt_lines from public, anon, authenticated;
grant all on public.prop_alt_lines to service_role;

-- latest fetch per key (the collector's change-only comparison, and the parlay builder's current ladder)
create or replace view public.prop_alt_lines_last as
select game_id, book, market, propline_player_id, kind, player_key, line, over_price, under_price, suspended, fetched_at
from (
  select l.*, max(l.fetched_at) over (partition by l.game_id, l.book, l.market, l.propline_player_id, l.kind) as last_at
  from public.prop_alt_lines l
) x
where fetched_at = last_at;
revoke all on public.prop_alt_lines_last from public, anon, authenticated;
grant select on public.prop_alt_lines_last to service_role;

-- the morning agent sees the proposed alt parlay with the shortlist
alter table public.content_shortlists add column if not exists alt_parlay jsonb;

create or replace function public.content_agent_shortlist(p_token text, p_date date)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_catalog
as $$
declare
  ok boolean;
  s  jsonb;
begin
  select p_token is not null and p_token = decrypted_secret into ok
  from vault.decrypted_secrets where name = 'content_agent_token';
  if not coalesce(ok, false) then
    raise exception 'invalid token';
  end if;
  select jsonb_build_object('post_date', post_date, 'version', version, 'created_at', created_at, 'candidates', candidates,
                            'alt_parlay', alt_parlay,
                            'picks_recorded', exists (select 1 from content_picks where pick_date = p_date))
  into s from content_shortlists where post_date = p_date;
  return s;                                          -- null: shortlist not built yet (retry later)
end;
$$;
revoke all on function public.content_agent_shortlist(text, date) from public;
grant execute on function public.content_agent_shortlist(text, date) to anon, authenticated, service_role;
