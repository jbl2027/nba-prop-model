-- 077: let the service role read v_parlay_pieces_plays (2026-12-11, user).
-- The view calls ops.am_dec / ops.amer_imp; function EXECUTE is checked against the caller, and 063 revoked am_dec
-- from everyone, so service-role reads failed "permission denied for function am_dec". Grants to service_role only:
-- anon / authenticated stay revoked (pure math helpers either way). Re-runnable.

grant usage on schema ops to service_role;
grant execute on function ops.am_dec(int) to service_role;
grant execute on function ops.amer_imp(numeric) to service_role;

-- check: select game_date, count(*), sum(profit) from v_parlay_pieces_plays group by 1 order by 1;
