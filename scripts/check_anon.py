"""Dashboard access check with the anon key (SUPABASE_ANON_KEY in .env; never printed).

    python -m scripts.check_anon

Signed-out visitors (anon) may read only the public pages (sql/016: the landing-page summary, Edge Results, CLV
aggregates); every other dashboard view (signed-in only since the frontend's supabase/auth-setup.sql), raw tables, the
stored tables (sql/014), the internal views, the signed-in functions (RPC, sql/020) and the content tables (sql/021,
admins only; the agent RPC needs its token) must be blocked. Each public view is then timed with a full select
(PostgREST's first 1,000 rows, best of 2): over SLOW_S seconds fails. Exit 1 on any failure. A view that does not exist
yet (sql file not applied) is reported as missing.
"""
from __future__ import annotations

import os
import sys
import time

import requests

VIEWS = ["v_public_summary", "v_public_edge_results", "v_clv_daily", "v_clv_by_market", "v_clv_by_book",
         "v_public_prop_days",    # sql/027: the daily public props pages (v_public_daily_props blocked since sql/062)
         "v_public_ncaab_ratings",   # sql/049 (see below)
         "v_public_props",   # sql/061: the public props pages (top 2 today once the paywall is live)
         "v_public_ncaab_results"]   # sql/066: NCAAB spread record + CLV (graded games only)
# sql/049 v_public_ncaab_ratings: college SEO page power rankings (game lines members-only, sql/050)
BLOCKED = ["v_projections_latest", "v_projection_versions", "v_results", "v_daily_accuracy", "v_games", "v_pipeline_health",
           "v_edges", "v_line_movement", "v_edge_flags", "v_clv", "v_edge_results", "v_edge_summary", "v_edge_thresholds",
           "prop_edges_grouped", "v_clv_offers", "v_clv_props", "v_edge_results_props",
           "profiles", "v_referral_counts", "v_utm_counts", "v_last_updated",
           "projections", "grades", "prop_lines", "prop_closing_lines", "projection_dists", "v_prop_probs", "v_projection_dists", "v_player_dists",
           "edge_pairs", "edge_calc", "clv_closing_main", "edges_live", "edges_grouped_live", "edge_flags_live",
           "line_movement_live", "edge_summary_live", "clv_offers_live", "clv_props_live", "clv_daily_live",
           "store_edges", "store_edge_flags", "store_clv_props", "store_refresh_runs", "indexnow_pings",
           "content_shortlists", "content_selections", "content_picks", "content_posts", "content_replies",
           "ncaab_predictions", "ncaab_paper_bets", "v_ncaab_paper", "ncaab_team_ratings", "ncaab_rule_config",
           "ncaab_lines", "ncaab_events", "ncaab_venues", "v_public_ncaab_games", "v_ncaab_board",
           "v_edge_rule_params",   # sql/053 member tools
           "v_edge_results_m", "v_ncaab_board_m", "v_public_daily_props", "subscriptions", "billing_settings", "paywall_testers",   # sql/061
           "user_bets", "user_bet_legs",   # sql/063
           "fast_lines", "fast_alt_lines", "parlay_pieces_store", "parlay_pieces_plays", "v_parlay_pieces_plays",   # sql/073
           "v_ncaab_rankings_m"]   # sql/076
BLOCKED_RPC = {"player_info": {"p_player_key": "1628983"}, "player_game_log": {"p_player_key": "1628983"},   # sql/020
               "alt3pm_ladder": {}, "alt3pm_tracked": {"p_date": "2026-11-19"}, "alt3pm_record": {},                           # sql/053
               "ncaab_game_detail": {"p_game_id": "401827000"},   # sql/060
               "ncaab_team_profile": {"p_team_id": "356"},   # sql/076
               "player_lines_today": {"p_player_key": "1628983"},   # sql/078
               # sql/061 paywall: members only; the billing RPCs need BILLING_TOKEN (a wrong one must fail)
               "ncaab_game_page": {"p_game_id": "401827000"}, "alt3pm_ladder_m": {}, "alt3pm_tracked_m": {"p_date": "2026-11-19"},
               "locked_preview": {}, "my_billing": {}, "paywall_tier": {}, "free_edge_keys": {"p_date": "2026-11-25"},
               "free_ncaab_game": {"p_date": "2026-11-25"},
               "ncaab_tracked": {"p_date": "2026-11-27"},   # sql/067 tracker CBB ATS tab (members)
               "parlay_pieces": {},   # sql/073 Parlay Pieces (members; Sharp sees all)
               "billing_get": {"p_token": "wrong", "p_user_id": "00000000-0000-0000-0000-000000000000"},
               "billing_save": {"p_token": "wrong", "p_user_id": "00000000-0000-0000-0000-000000000000", "p": {}},
               # sql/063 My Bets: members only
               "log_bet": {"p": {}}, "delete_bet": {"p_id": "00000000-0000-0000-0000-000000000000"},
               "update_bet": {"p_id": "00000000-0000-0000-0000-000000000000", "p": {}},
               "settle_bet": {"p_id": "00000000-0000-0000-0000-000000000000", "p_status": "won"},
               # sql/021: callable by anon, but only with the agent token (a wrong one must fail)
               "content_agent_shortlist": {"p_token": "wrong", "p_date": "2026-10-25"},
               # sql/029: reply agent, same token
               "content_agent_board": {"p_token": "wrong", "p_date": "2026-11-06"},
               "content_agent_check": {"p_token": "wrong", "p_date": "2026-11-06", "p_props": []},
               "content_agent_submit_replies": {"p_token": "wrong", "p_date": "2026-11-06", "p_replies": []},
               "content_reply_verdict": {"p_date": "2026-11-06", "p_player_key": "1", "p_market": "pts", "p_side": "over",
                                         "p_line": 1}}
SLOW_S = 1.5


def main() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    except ImportError:
        pass
    url, key = os.environ["SUPABASE_URL"].strip().rstrip("/"), os.environ["SUPABASE_ANON_KEY"].strip()
    h = {"apikey": key, "Authorization": f"Bearer {key}"}
    bad = False
    print("| object | expected | HTTP | result |\n|---|---|---|---|")
    for name, want in [(v, "readable") for v in VIEWS] + [(t, "blocked") for t in BLOCKED]:
        r = requests.get(f"{url}/rest/v1/{name}", params={"select": "*", "limit": "1"}, headers=h, timeout=30)
        if r.status_code == 200:
            got = f"readable ({len(r.json())} row{'s' * (len(r.json()) != 1)} in sample)"
        elif r.status_code == 404 or "PGRST205" in r.text or "does not exist" in r.text:
            got = "missing (not created yet)"
        else:
            got = "blocked"
        ok = got.startswith(want) or (want == "blocked" and got.startswith("missing"))
        bad |= not ok
        print(f"| {name} | {want} | {r.status_code} | {got}{'' if ok else ' **FAIL**'} |")
    for name, args in BLOCKED_RPC.items():
        r = requests.post(f"{url}/rest/v1/rpc/{name}", json=args, headers=h, timeout=30)
        got = ("readable" if r.status_code == 200 else
               "missing (not created yet)" if r.status_code == 404 or "PGRST202" in r.text else "blocked")
        ok = got != "readable"
        bad |= not ok
        print(f"| rpc/{name} | blocked | {r.status_code} | {got}{'' if ok else ' **FAIL**'} |")
    print("\n| view | rows | seconds (full select, best of 2) |\n|---|---|---|")
    for name in VIEWS:
        secs = []
        for _ in range(2):
            t0 = time.perf_counter()
            r = requests.get(f"{url}/rest/v1/{name}", params={"select": "*"}, headers=h, timeout=60)
            secs.append(time.perf_counter() - t0)
        slow = r.status_code >= 300 or min(secs) > SLOW_S
        bad |= slow
        rows = len(r.json()) if r.status_code < 300 else f"HTTP {r.status_code}"
        print(f"| {name} | {rows} | {min(secs):.2f}{f' **FAIL** (> {SLOW_S} s)' if slow else ''} |")
    print("\nPASS" if not bad else "\nFAIL")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
