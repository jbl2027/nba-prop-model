-- sql/056 (2026-11-21, user: "that's the whole point so it does it every day automatically"): the morning content agent
-- researches and writes the college basketball posts too. scripts/content.py shortlist stores the day's NCAAB value plays
-- (with the automatic screens) here; the agent reads them with content_agent_ncaab and submits 0-4 researched picks
-- with copy through content_agent_submit_ncaab (same Vault token as the NBA RPCs, never the service key);
-- scripts/content.py ncaab builds the posts from that selection (automatic picks if there is none). Re-runnable. Needs 021.
create table if not exists public.content_ncaab_shortlists (
  post_date    date primary key,
  candidates   jsonb not null,               -- [{key, label, matchup, tip_utc, market, side, line, book, price, ev, model_line,
                                             --   edge, move, books, screen (null = eligible), auto_note}]
  created_at   timestamptz not null default now(),
  selection    jsonb,                        -- {intro, picks: [{key, card, note, card_note, reddit}], passed: text}
  selected_at  timestamptz
);
alter table public.content_ncaab_shortlists enable row level security;
revoke all on public.content_ncaab_shortlists from public, anon, authenticated;
grant all on public.content_ncaab_shortlists to service_role;

create or replace function public.content_agent_ncaab(p_token text, p_date date)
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
  select jsonb_build_object('post_date', post_date, 'created_at', created_at, 'candidates', candidates,
                            'selection', selection, 'selected_at', selected_at,
                            'posts_built', exists (select 1 from content_posts where post_date = p_date and slot = 'ncaab'))
  into s from content_ncaab_shortlists where post_date = p_date;
  return s;                                          -- null: no NCAAB shortlist today (no games / not built yet)
end;
$$;
revoke all on function public.content_agent_ncaab(text, date) from public;
grant execute on function public.content_agent_ncaab(text, date) to anon, authenticated, service_role;

create or replace function public.content_agent_submit_ncaab(p_token text, p_date date, p_selection jsonb)
returns text
language plpgsql
volatile
security definer
set search_path = public, pg_catalog
as $$
declare
  ok boolean;
  cands jsonb;
  pk jsonb;
  n int := 0;
  ncard int := 0;
  txt text;
begin
  select p_token is not null and p_token = decrypted_secret into ok
  from vault.decrypted_secrets where name = 'content_agent_token';
  if not coalesce(ok, false) then
    raise exception 'invalid token';
  end if;
  select candidates into cands from content_ncaab_shortlists where post_date = p_date;
  if cands is null then
    raise exception 'no NCAAB shortlist for %', p_date;
  end if;
  if exists (select 1 from content_posts where post_date = p_date and slot = 'ncaab') then
    raise exception 'NCAAB posts for % are already built', p_date;
  end if;
  if jsonb_typeof(p_selection -> 'picks') is distinct from 'array' then
    raise exception 'selection needs a picks array (empty = no college picks today)';
  end if;
  for pk in select * from jsonb_array_elements(p_selection -> 'picks') loop
    n := n + 1;
    if not exists (select 1 from jsonb_array_elements(cands) c
                   where c ->> 'key' = pk ->> 'key' and (c -> 'screen') is not distinct from 'null'::jsonb) then
      raise exception 'pick % is not an eligible candidate (unknown key or screened out)', pk ->> 'key';
    end if;
    if coalesce((pk ->> 'card')::boolean, false) then ncard := ncard + 1; end if;
    if length(coalesce(pk ->> 'reddit', '')) < 120 then
      raise exception 'pick %: the reddit write-up is missing or too short', pk ->> 'key';
    end if;
    if length(coalesce(pk ->> 'card_note', '')) > 170 or length(coalesce(pk ->> 'note', '')) > 400 then
      raise exception 'pick %: card_note max 170 chars, note max 400', pk ->> 'key';
    end if;
  end loop;
  if n > 4 then raise exception 'at most 4 picks (got %)', n; end if;
  if ncard > 2 then raise exception 'at most 2 picks on the card (got %)', ncard; end if;
  if n > 0 and ncard = 0 then raise exception 'mark 1-2 picks with card: true'; end if;
  txt := lower(p_selection::text);
  if txt ~ '(https?://|www\.|\*\*|\mlock\M|guarantee)' then
    raise exception 'no links, ** bold, "lock" or "guarantee" in the copy';
  end if;
  update content_ncaab_shortlists set selection = p_selection, selected_at = now() where post_date = p_date;
  return format('stored %s NCAAB picks (%s on the card) for %s', n, ncard, p_date);
end;
$$;
revoke all on function public.content_agent_submit_ncaab(text, date, jsonb) from public;
grant execute on function public.content_agent_submit_ncaab(text, date, jsonb) to anon, authenticated, service_role;
