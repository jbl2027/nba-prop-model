"""sql/013 CLV views on DuckDB (schema load as in test_edge_views, plus 010 and 013): once per prop with the best
flag-time offer, per-book rows, median consensus fallback, no closing line before tip, preseason excluded, no
Price CLV for PrizePicks/Underdog, and the daily / market / book aggregates. Also sql/016's public views."""
import datetime as dt

import pytest

from tests.test_edge_views import DFS_CLV, PROJECTION_DISTS, load_fixture, q, statements, ts

duckdb = pytest.importorskip("duckdb")
UTC = dt.timezone.utc


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect()
    for f in ("001_backfill_schema.sql", "002_daily_pipeline.sql", "003_dashboard_views.sql", "004_prop_lines.sql",
              "005_prop_prune.sql"):
        for s in statements(f):
            c.execute(s)
    c.execute("alter table prop_lines add column change_kind text")
    c.execute(PROJECTION_DISTS)
    for s in DFS_CLV:
        c.execute(s)
    for f in ("042_edge_rule_v2.sql", "007_edge_views.sql", "010_closing_fallback.sql", "013_clv_views.sql", "007_edge_views.sql",
              "013_clv_views.sql", "015_edge_results_props.sql", "016_public_pages.sql"):
        for s in statements(f):
            c.execute(s)
    load_fixture(c)
    now = dt.datetime.now(UTC).replace(microsecond=0)

    def game(gid, season_type, tip):
        c.execute(f"insert into games (game_id, season, season_type, game_date, tip_utc, home, away) values "
                  f"('{gid}', '2025-26', '{season_type}', date '{tip.date()}', {ts(tip)}, 'NYK', 'PHI')")

    def proj(gid, tip, asof, pk, pts, gdate=None):
        c.execute("insert into projections (run_id, run_kind, mode, model_version, game_id, game_date, tip_utc, asof_utc, "
                  "team, opp, is_home, player_key, player_name, p_play, confidence, proj_pts, proj_reb, proj_pra) values "
                  f"('m_{gid}', 'live', 'morning', 'structural-v1', '{gid}', date '{gdate or tip.date()}', {ts(tip)}, "
                  f"{ts(asof)}, 'PHI', 'NYK', false, '{pk}', 'P{pk}', 0.95, 'normal', {pts}, 5, {pts + 12})")

    def line(gid, book, pk, ln, o, u, at, closing=False):
        c.execute("insert into prop_lines (game_id, book, market, propline_player_id, player_key, line, over_price, "
                  "under_price, line_type, suspended, is_closing, fetched_at) values "
                  f"('{gid}', '{book}', 'pts', 'nba:{pk}', '{pk}', {ln}, {o if o is not None else 'null'}, "
                  f"{u if u is not None else 'null'}, 'main', false, {str(closing).lower()}, {ts(at)})")

    tip0 = dt.datetime(2026, 1, 10, 0, 30, tzinfo=UTC)
    game("g0", "regular", tip0)
    game("g1", "regular", now + dt.timedelta(hours=6))
    # g0 player 5: chosen book (DK, best price on the lowest line) has no closing line -> median of FD 27.5, MGM 28.5,
    # PIN 29.5 = 28.5 (PrizePicks' 40.5 close ignored)
    m_asof = dt.datetime(2026, 1, 9, 15, 0, tzinfo=UTC)
    c.execute("insert into projections (run_id, run_kind, mode, model_version, game_id, game_date, tip_utc, asof_utc, team, "
              "opp, is_home, player_key, player_name, p_play, confidence, proj_pts, proj_reb, proj_pra) values "
              f"('m0', 'live', 'morning', 'structural-v1', 'g0', date '2026-01-09', {ts(tip0)}, {ts(m_asof)}, 'PHI', 'NYK', "
              "false, '5', 'Fallback Guy', 0.95, 'normal', 30, 5, 42)")
    at = dt.datetime(2026, 1, 9, 14, 0, tzinfo=UTC)
    line("g0", "draftkings", "5", 25.5, -105, -115, at)
    line("g0", "fanduel", "5", 25.5, -115, -105, at)
    line("g0", "prizepicks", "5", 24.5, 100, 100, at)
    close = dt.datetime(2026, 1, 10, 0, 10, tzinfo=UTC)
    for book, ln in (("fanduel", 27.5), ("betmgm", 28.5), ("pinnacle", 29.5), ("prizepicks", 40.5)):
        line("g0", book, "5", ln, -110, -110, close, closing=True)
    # g3: tips in 10 min; a closing-window snapshot exists but the game has not tipped -> no closing line yet
    tip3 = now + dt.timedelta(minutes=10)
    game("g3", "regular", tip3)
    c.execute(f"insert into prop_events values ('g3', 'pe3', date '{tip3.date()}', {ts(tip3)}, 'NYK', 'PHI', {ts(now)})")
    # dated before the Monte Carlo switch: this fixture has no distributions, and from 2026-11-08 projection edges
    # are no longer flagged (sql/007)
    proj("g3", tip3, now - dt.timedelta(hours=3), "7", 30, gdate="2026-01-12")
    line("g3", "draftkings", "7", 25.5, -110, -110, now - dt.timedelta(hours=4))
    line("g3", "draftkings", "7", 27.5, -110, -110, now - dt.timedelta(minutes=5), closing=True)
    # g4: preseason, already played, with a closing line -> excluded everywhere
    tip4 = dt.datetime(2026, 1, 8, 0, 0, tzinfo=UTC)
    game("g4", "preseason", tip4)
    c.execute(f"insert into prop_events values ('g4', 'pe4', date '2026-01-07', {ts(tip4)}, 'NYK', 'PHI', {ts(tip4)})")
    proj("g4", tip4, tip4 - dt.timedelta(hours=8), "8", 30, gdate="2026-01-07")
    line("g4", "draftkings", "8", 25.5, -110, -110, tip4 - dt.timedelta(hours=9))
    line("g4", "draftkings", "8", 26.5, -110, -110, tip4 - dt.timedelta(minutes=20), closing=True)
    return c


def test_offers_per_book_with_dfs_price_clv_null(con):
    o = {(r["player_key"], r["book"]): r for r in q(con, "select * from v_clv_offers where game_id = 'g0'")}
    assert {k[1] for k in o if k[0] == "1"} == {"draftkings", "fanduel", "prizepicks"}
    dk, pp = o[("1", "draftkings")], o[("1", "prizepicks")]
    assert dk["closing_line"] == 26.5 and dk["line_clv"] == 2.0 and dk["closing_source"] == "closing"
    assert pp["closing_line"] == 25.5 and pp["line_clv"] == 1.0
    assert pp["is_dfs"] and pp["price_clv"] is None and pp["flag_no_vig"] is None and pp["closing_no_vig"] is None


def test_props_once_with_best_offer(con):
    p = q(con, "select * from v_clv_props where game_id = 'g0' and player_key = '1'")
    assert len(p) == 1 and p[0]["book_count"] == 3
    assert p[0]["book"] == "fanduel"                                   # 24.5 at -105 beats DK 24.5 at -110; PP excluded
    assert p[0]["closing_line"] == 25.5 and p[0]["line_clv"] == 1.0 and p[0]["closing_source"] == "closing"


def test_consensus_fallback_median_line_only(con):
    p = q(con, "select * from v_clv_props where game_id = 'g0' and player_key = '5'")[0]
    assert p["book"] == "draftkings" and p["closing_source"] == "consensus_fallback"
    assert float(p["closing_line"]) == 28.5 and float(p["line_clv"]) == 3.0 and p["consensus_books"] == 3
    assert p["price_clv"] is None and p["closing_price"] is None and p["clv_direction"] == "toward model"


def test_no_closing_line_before_tip(con):
    o = q(con, "select * from v_clv_offers where game_id = 'g3'")
    assert len(o) == 1 and not o[0]["started"] and o[0]["closing_line"] is None and o[0]["clv_direction"] == "no closing line"
    assert q(con, "select has_closing from v_clv_props where game_id = 'g3'")[0]["has_closing"] is False


def test_preseason_excluded(con):
    for v in ("v_clv_offers", "v_clv_props"):
        assert q(con, f"select count(*) as n from {v} where game_id = 'g4'")[0]["n"] == 0


def test_aggregates(con):
    d = q(con, "select * from v_clv_daily where game_date = date '2026-01-09'")[0]
    assert d["props"] == 2 and d["with_closing"] == 2 and d["consensus_fallback"] == 1 and d["toward_model"] == 2
    assert float(d["line_clv_sum"]) == 4.0 and d["line_clv_n"] == 2
    b = {r["book"]: r for r in q(con, "select * from v_clv_by_book where game_date = date '2026-01-09'")}
    assert b["prizepicks"]["price_clv_n"] == 0 and b["draftkings"]["offers"] == 2
    m = q(con, "select * from v_clv_by_market where game_date = date '2026-01-09'")
    assert [(r["market"], r["props"]) for r in m] == [("pts", 2)]


def test_public_views(con):
    pub = q(con, "select * from v_public_edge_results")
    props = q(con, "select * from v_edge_results_props")
    assert pub and all(r["result"] != "pending" for r in pub)                   # graded picks only
    assert len(pub) == len([r for r in props if r["result"] != "pending"]) < len(props)
    s = {r["period"]: r for r in q(con, "select * from v_public_summary order by sort")}
    assert list(s) == ["last_night", "last_7_days", "season"]
    g = [r for r in props if r["scope"] == "best" and r["is_final"] and r["result"] in ("win", "loss", "push")]
    last = max(r["game_date"] for r in g)
    for k in s.values():
        x = [r for r in g if k["from_date"] <= r["game_date"] <= k["to_date"]]
        w, l = sum(r["result"] == "win" for r in x), sum(r["result"] == "loss" for r in x)
        assert k["to_date"] == last and k["picks"] == len(x) and (k["wins"], k["losses"]) == (w, l)
        assert float(k["units"]) == round(sum(float(r["profit"]) for r in x if r["profit"] is not None), 2)
        assert (k["hit_rate"] is None) == (w + l == 0)
    d = q(con, "select * from v_clv_daily where game_date = date '2026-01-09'")[0]
    assert s["last_night"]["to_date"] == dt.date(2026, 1, 9) and s["season"]["from_date"] == dt.date(2025, 8, 1)
    # beat-the-close = Edge Results' rule (2026-11-18): best / final props with a closing line, line or price moved our way
    k = q(con, "select line_clv, price_clv from v_edge_results_props where scope = 'best' and is_final and line_clv is not null "
               "and game_date = date '2026-01-09'")
    tw = sum(1 for r in k if float(r["line_clv"]) > 0 or (float(r["line_clv"]) == 0 and float(r["price_clv"] or 0) > 0))
    assert s["last_night"]["clv_props"] == len(k) and float(s["last_night"]["clv_beat"]) == pytest.approx(tw / len(k), abs=1e-4)
    assert d["with_closing"] >= 1
