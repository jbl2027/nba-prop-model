-- 062: LAUNCH DAY ONLY, on the user's go (after sql/061, the site's billing branch shipped, and the live Stripe key
-- in place). Turns the paywall on for everyone and closes the old member-readable names the site no longer reads
-- (it reads v_public_props, v_edge_results_m, v_ncaab_board_m, ncaab_game_page, alt3pm_*_m since the billing build).

update public.billing_settings set paywall_on = true, updated_at = now() where id = 1;
delete from public.subscriptions where livemode is distinct from true;   -- test-mode trials from testing
delete from public.paywall_testers;                                      -- admins are unrestricted again

revoke select on public.v_public_daily_props from anon, authenticated;            -- public pages read v_public_props
revoke select on public.v_edge_results_props, public.v_ncaab_board, public.v_public_ncaab_games,
                 public.v_edge_flags, public.v_edge_summary, public.v_clv_offers, public.v_clv_props
  from authenticated;                                                              -- today's picks without the gate
revoke execute on function public.ncaab_game_detail(text), public.alt3pm_ladder(date), public.alt3pm_tracked(date)
  from authenticated;

-- Re-running sql/016 or sql/032 re-grants some of these: re-run this file after them while the paywall is live.
--
-- Rollback (paywall off, old grants back):
--   update public.billing_settings set paywall_on = false, updated_at = now() where id = 1;
--   grant select on public.v_public_daily_props to anon, authenticated;
--   grant select on public.v_edge_results_props, public.v_ncaab_board, public.v_public_ncaab_games, public.v_edge_flags,
--                   public.v_edge_summary, public.v_clv_offers, public.v_clv_props to authenticated;
--   grant execute on function public.ncaab_game_detail(text), public.alt3pm_ladder(date), public.alt3pm_tracked(date)
--     to authenticated;
