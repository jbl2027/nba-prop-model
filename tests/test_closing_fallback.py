"""sql/010 closing-line fallback on DuckDB (same schema load as test_edge_views): a game with a closing snapshot
keeps it; a tipped game without one falls back to each key's last line before tip, aged from the game's last
successful snapshot; a game that has not tipped gets nothing yet; 007's views still build on top."""
import datetime as dt

import pytest

from tests.test_edge_views import PROJECTION_DISTS, load_fixture, q, statements, ts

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
    for f in ("042_edge_rule_v2.sql", "007_edge_views.sql", "010_closing_fallback.sql", "007_edge_views.sql"):   # either order
        for s in statements(f):
            c.execute(s)
    load_fixture(c)
    # g2: tipped yesterday, last runs at 3.5 h and 50 min before tip, none in the final 30 min
    tip = dt.datetime(2026, 1, 11, 0, 0, tzinfo=UTC)
    c.execute(f"insert into prop_events values ('g2', 'pe2', date '2026-01-10', {ts(tip)}, 'BOS', 'MIA', {ts(tip)})")
    for at in (tip - dt.timedelta(minutes=210), tip - dt.timedelta(minutes=50)):
        c.execute(f"insert into prop_snapshots values ('r{at:%H%M}', 'g2', 'pe2', {ts(tip)}, {ts(at)}, "
                  f"{(tip - at).seconds / 60}, false, 200, 3, 1)")
    for book, ln, mins in (("draftkings", 18.5, 210), ("draftkings", 19.5, 50), ("fanduel", 18.5, 210)):
        at = tip - dt.timedelta(minutes=mins)
        c.execute("insert into prop_lines (game_id, book, market, propline_player_id, player_key, line, over_price, "
                  f"under_price, line_type, suspended, is_closing, fetched_at) values ('g2', '{book}', 'pts', 'nba:2', '2', "
                  f"{ln}, -110, -110, 'main', false, false, {ts(at)})")
    return c


def test_closing_snapshot_kept(con):
    g0 = q(con, "select * from prop_closing_lines where game_id = 'g0' order by book")
    assert {r["closing_source"] for r in g0} == {"closing"} and len(g0) == 3
    assert float(g0[0]["minutes_before_tip"]) == 20.0                       # 00:10 snapshot, 00:30 tip


def test_fallback_uses_last_line_and_stores_age(con):
    g2 = {r["book"]: r for r in q(con, "select * from prop_closing_lines where game_id = 'g2'")}
    assert set(g2) == {"draftkings", "fanduel"} and {r["closing_source"] for r in g2.values()} == {"last_snapshot"}
    assert g2["draftkings"]["line"] == 19.5
    assert g2["fanduel"]["line"] == 18.5                                    # unchanged since 210 min: confirmed at 50
    assert {float(r["minutes_before_tip"]) for r in g2.values()} == {50.0}


def test_untipped_game_has_no_closing_yet(con):
    assert q(con, "select count(*) as n from prop_closing_lines where game_id = 'g1'")[0]["n"] == 0


def test_edge_views_still_build(con):
    assert q(con, "select count(*) as n from v_clv")[0]["n"] >= 1
