-- 032: signed-in (authenticated) read access on the dashboard views, restored after a view re-run (2026-11-07: re-running
-- 007 -> 027 recreated the views and dropped these grants; the site showed "permission denied for view
-- prop_edges_grouped"). Same grants as the frontend's supabase/auth-setup.sql section 5, for the views 007 / 012 / 013 /
-- 014 / 015 recreate. Run LAST after any of those (re-run order: 007, 010, 012, 013, 014, 015, 016, 027, 032).
-- Never grants anon (016 decides the public pages). Re-runnable.
grant select on public.v_edges, public.prop_edges_grouped, public.v_edge_flags, public.v_edge_results,
  public.v_edge_results_props, public.v_edge_summary, public.v_edge_thresholds, public.v_clv, public.v_clv_props,
  public.v_clv_offers, public.v_clv_daily, public.v_clv_by_market, public.v_clv_by_book to authenticated;

-- admin-only page (security_invoker + the admin-read policies on its tables, auth-setup.sql)
grant select on public.v_line_movement to authenticated;
alter view public.v_line_movement set (security_invoker = true);
