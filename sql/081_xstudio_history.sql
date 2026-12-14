-- 081: X Studio post history for the agent (2026-12-14, user: "i havent seen any x studio posts").
-- The X connector started returning "Forbidden" on our own timeline (from ~12/10), and the routine was told to post
-- nothing when it can't see what it already posted, so X Studio went silent. Our own record of every studio post lives
-- in content_posts (slot 'studio'): this returns it, so the no-repeat check no longer depends on X.
-- Agent: python3 -m nbaprops.content.agent_rpc history history.json
create or replace function public.content_agent_studio_history(p_token text, p_date date)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_catalog
as $$
begin
  if not public.content_agent_ok(p_token) then
    raise exception 'invalid token';
  end if;
  return coalesce((
    select jsonb_agg(jsonb_build_object(
             'date', post_date, 'name', name, 'text', body, 'media', title,
             'card_type', card ->> 'type', 'card_title', card ->> 'title', 'went_out', buffer_status = 'sent')
           order by post_date desc, sort)
    from content_posts
    where slot = 'studio' and platform = 'x' and post_date between p_date - 60 and p_date), '[]'::jsonb);
end;
$$;
revoke all on function public.content_agent_studio_history(text, date) from public;
grant execute on function public.content_agent_studio_history(text, date) to anon, authenticated, service_role;

-- Check: select jsonb_array_length(public.content_agent_studio_history('<agent token>', current_date));
