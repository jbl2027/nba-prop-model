-- 080: a failed renewal ends paid access until it's paid (2026-12-13, user). The first 3 trials to end (launch day sign-ups)
-- all failed (2 insufficient funds on debit / a pay app, 1 "transaction not allowed") and kept Pro / Sharp while Stripe retried.
-- past_due now = free tier. When a retry or a new card succeeds, Stripe sends customer.subscription.updated (status active)
-- -> billing_save -> access comes back on its own. Same change made in 061 (so a re-run of 061 keeps it).
create or replace function public.paywall_tier()
returns text
language plpgsql stable security definer
set search_path = public, pg_catalog
as $$
declare
  claims jsonb := nullif(current_setting('request.jwt.claims', true), '')::jsonb;
  uid    uuid;
  t      text;
begin
  if claims is null or coalesce(claims ->> 'role', '') <> 'authenticated' then
    return 'sharp';                                  -- SQL editor, cron, service role, token RPCs
  end if;
  uid := (claims ->> 'sub')::uuid;
  if not paywall_active() then
    return 'sharp';                                  -- before launch: everything stays open
  end if;
  if not exists (select 1 from paywall_testers where user_id = uid) and has_role(uid, 'admin') then
    return 'sharp';
  end if;
  select s.tier into t from subscriptions s
  where s.user_id = uid and s.status in ('trialing', 'active')
    and coalesce(s.current_period_end, now()) > now() - interval '3 days';
  return coalesce(t, 'free');
end;
$$;

-- Check: the members whose renewal failed (expect 3 on 2026-12-13), now on the free tier.
select status, tier, count(*) from subscriptions group by 1, 2 order by 1, 2;
