"""sql/003 dashboard views, executed on DuckDB with the real CREATE statements from sql/001-003 and
synthetic rows (Postgres-only statements such as grants and RLS are skipped). Needs duckdb (dev only)."""
import re
from pathlib import Path

import pytest

duckdb = pytest.importorskip("duckdb")
SQL = Path(__file__).resolve().parents[1] / "sql"


def statements(name):
    text = re.sub(r"--[^\n]*", "", (SQL / name).read_text(encoding="utf-8"))
    for s in text.split(";"):
        s = s.strip()
        low = s.lower()
        if not s or "function" in low or low.startswith(("alter", "revoke", "grant", "create index")):
            continue
        s = re.sub(r"references \w+ \(\w+\)", "", s).replace("jsonb", "varchar")
        yield s


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect()
    for f in ("001_backfill_schema.sql", "002_daily_pipeline.sql", "003_dashboard_views.sql"):
        for s in statements(f):
            c.execute(s)
    ins = lambda t, rows: [c.execute(f"insert into {t} by name select * from (values {r}) v({rows[0]})")
                           for r in rows[1:]]
    ins("games", ["game_id, season, season_type, game_date, tip_utc, home, away, home_score, away_score",
                  "('g1', '2026-27', 'regular', date '2026-10-20', timestamptz '2026-10-20 23:30:00+00', 'NYK', 'PHI', 110, 104)",
                  "('g2', '2026-27', 'regular', date '2026-10-21', timestamptz '2026-10-21 23:30:00+00', 'BOS', 'DET', null, null)"])
    ins("game_lines", ["game_id, source, spread_home, total, fetched_at_utc, is_historical_closing",
                       "('g1', 'espn_pickcenter_live', -4.5, 232.5, timestamptz '2026-10-20 14:00:00+00', false)",
                       "('g1', 'espn_pickcenter_live', -5.0, 231.5, timestamptz '2026-10-20 21:30:00+00', false)",
                       "('g1', 'espn_pickcenter_closing', -6.0, 230.0, timestamptz '2026-10-21 09:00:00+00', false)"])
    cols = ("run_id, run_kind, mode, model_version, game_id, game_date, tip_utc, asof_utc, team, opp, is_home, "
            "player_key, espn_player_id, player_name, pos_group, p_play, confidence, proj_min, proj_pts, proj_reb, "
            "proj_ast, proj_fg3m, proj_stl, proj_blk, proj_tov, proj_pra, proj_pr, proj_pa, proj_ra")
    row = lambda run, kind, mode, asof, pts: (
        f"('{run}', '{kind}', '{mode}', 'structural-v1', 'g1', date '2026-10-20', timestamptz '2026-10-20 23:30:00+00', "
        f"timestamptz '{asof}', 'PHI', 'NYK', false, '1', 'e1', 'Tyrese Maxey', 'G', 0.9, 'medium', 36, {pts}, 4, 6, "
        f"2.5, 1, 0.5, 2, {pts + 10}, {pts + 4}, {pts + 6}, 10)")
    ins("projections", [cols, row("m", "live", "morning", "2026-10-20 14:00:00+00", 24),
                        row("p", "live", "pretip", "2026-10-20 21:30:00+00", 26),
                        row("t", "test", "morning", "2026-10-21 01:00:00+00", 99)])
    ins("players", ["nba_player_id, player_name, position", "(1, 'Tyrese Maxey', 'PG')"])
    gcols = ("run_id, game_id, player_key, run_kind, mode, game_date, played, dq_excluded, p_play, confidence, "
             "act_min, act_pts, act_reb, act_ast, act_fg3m, act_stl, act_blk, act_tov, act_pra, act_pr, act_pa, act_ra, "
             "err_min, err_pts, err_reb, err_ast, err_fg3m, err_stl, err_blk, err_tov, err_pra, err_pr, err_pa, err_ra, graded_utc")
    grade = lambda run, pts: (f"('{run}', 'g1', '1', 'live', 'x', date '2026-10-20', true, false, 0.9, 'medium', "
                              f"38, 30, 5, 7, 3, 1, 0, 3, 42, 35, 37, 12, -2, {pts - 30}, -1, -1, -0.5, 0, 0.5, -1, "
                              f"{pts - 32}, {pts - 31}, {pts - 31}, -2, timestamptz '2026-10-21 09:00:00+00')")
    ins("grades", [gcols, grade("m", 24), grade("p", 26)])
    ins("baseline_preds", ["game_id, player_key, method, game_date, season, source, n_games, b_min, b_pts, b_reb, b_ast, "
                           "b_fg3m, b_stl, b_blk, b_tov, b_pra, b_pr, b_pa, b_ra, computed_utc",
                           "('g1', '1', 'season_avg', date '2026-10-20', '2026-27', 'last_season', 70, 37, 26.5, 4, 6, "
                           "3, 1, 0.5, 2.5, 36.5, 30.5, 32.5, 10, timestamptz '2026-10-21 09:00:00+00')"])
    ins("pipeline_runs", ["run_id, run_kind, mode, target_date, asof_utc, started_utc, finished_utc, status, model_version",
                          "('a', 'live', 'morning', date '2026-10-20', timestamptz '2026-10-20 14:00:00+00', "
                          "timestamptz '2026-10-20 14:00:00+00', timestamptz '2026-10-20 14:02:00+00', 'ok', 'structural-v1')",
                          "('b', 'live', 'morning', date '2026-10-21', timestamptz '2026-10-21 14:00:00+00', "
                          "timestamptz '2026-10-21 14:00:00+00', timestamptz '2026-10-21 14:01:00+00', 'failed', 'structural-v1')"])
    ins("data_quality", ["dq_id, espn_game_id, \"check\", status", "('x', 'g1', 'pts_sum_mismatch', 'open')",
                         "('y', 'g1', 'no_espn_box', 'fixed')"])
    return c


def q(con, sql):
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def test_latest_and_versions_live_only(con):
    v = q(con, "select * from v_projection_versions order by created_at")
    assert [r["version"] for r in v] == ["morning", "pre-tip"]                 # test run excluded
    lt = q(con, "select * from v_projections_latest")
    assert len(lt) == 1 and lt[0]["version"] == "pre-tip" and float(lt[0]["pts"]) == 26
    r = lt[0]
    assert r["matchup"] == "PHI @ NYK" and r["home_away"] == "away" and r["position"] == "PG"
    assert float(r["exp_min"]) == pytest.approx(32.4)


def test_results_use_last_version_before_tip(con):
    r = q(con, "select * from v_results")
    assert len(r) == 1 and r[0]["version"] == "pre-tip" and float(r[0]["proj_pts"]) == 26
    assert r[0]["graded"] and float(r[0]["err_pts"]) == -4


def test_daily_accuracy_model_vs_baseline(con):
    a = {r["stat"]: r for r in q(con, "select * from v_daily_accuracy")}
    assert len(a) == 12
    pts = a["PTS"]
    assert pts["n_graded"] == 1 and float(pts["model_mae"]) == 4 and float(pts["baseline_mae"]) == 3.5
    assert float(pts["model_mae_7d"]) == 4 and pts["n_compared"] == 1


def test_games_line_and_status(con):
    g = {r["game_id"]: r for r in q(con, "select * from v_games")}
    assert g["g1"]["status"] == "final" and g["g1"]["line_type"] == "pregame" and g["g1"]["spread_home"] == -5.0
    assert g["g2"]["line_type"] is None and g["g2"]["status"] in ("scheduled", "awaiting result")


def test_pipeline_health(con):
    h = {r["job"]: r for r in q(con, "select * from v_pipeline_health")}
    assert list(h) == ["overnight", "early", "morning", "pre-tip"]
    assert h["morning"]["last_run_status"] == "failed" and str(h["morning"]["last_success_date"]) == "2026-10-20"
    assert h["overnight"]["last_success_utc"] is None and h["morning"]["open_dq_issues"] == 1
