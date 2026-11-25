"""sql/007 edge views on DuckDB with the real CREATE statements from sql/001-005 and 007 plus the projection_dists
table of sql/008 (copied below; 008 lives on the phase2 branch). Fixture: a past game with morning / pre-tip flags,
closing lines, a distribution row and grades, and today's slate (relative to now, so v_edges sees "today")."""
import datetime as dt
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

duckdb = pytest.importorskip("duckdb")
SQL = Path(__file__).resolve().parents[1] / "sql"
ET = ZoneInfo("America/New_York")
PROJECTION_DISTS = """create table projection_dists (
  run_id text not null, game_id text not null, player_key text not null, q smallint[] not null,
  mean_x10 smallint[] not null, sf_lo smallint[] not null, sf_n smallint[] not null, sf_off smallint[] not null,
  sf smallint[] not null, m6_x10 smallint[], recal text not null, primary key (run_id, game_id, player_key))"""

# sql/044 objects in DuckDB form (the Postgres file has plpgsql functions)
DFS_CLV = [
    """create macro nv_side(o, u, side) as case when o is null or u is null then null else
         (case when side = 'over' then (case when o < 0 then -o / (100.0 - o) else 100.0 / (o + 100.0) end)
               else (case when u < 0 then -u / (100.0 - u) else 100.0 / (u + 100.0) end) end)
         / ((case when o < 0 then -o / (100.0 - o) else 100.0 / (o + 100.0) end)
            + (case when u < 0 then -u / (100.0 - u) else 100.0 / (u + 100.0) end)) end""",
    """create table if not exists prop_alt_lines (game_id text, book text, market text, kind text, variant text,
         propline_player_id text, player_key text, line double, over_price int, under_price int, suspended boolean,
         book_changed_at timestamptz, is_closing boolean, change_kind text, fetched_at timestamptz)""",
    """create table if not exists prop_alt_pp_last (game_id text, player_key text, market text, line double,
         variant text, over_price int, under_price int, fetched_at timestamptz)""",
]


def statements(name):
    text = re.sub(r"--[^\n]*", "", (SQL / name).read_text(encoding="utf-8"))
    for s in text.split(";"):
        s = s.strip()
        low = s.lower()
        if not s or "function" in low or low.startswith(("alter", "revoke", "grant", "create index", "create unique index",
                                                        "insert into storage", "on conflict", "select cron.")):
            continue
        yield re.sub(r"references \w+ \(\w+\)", "", s).replace("jsonb", "varchar").replace("materialized view", "view")


def ts(t: dt.datetime) -> str:
    return f"timestamptz '{t.astimezone(dt.timezone.utc):%Y-%m-%d %H:%M:%S}+00'"


def dist(pts_lo: int, pts_sf: list[float]) -> tuple:
    """A projection_dists row with only a PTS survival window (other stats: empty windows)."""
    lo, n = [0] * 12, [0] * 12
    lo[1], n[1] = pts_lo, len(pts_sf)
    off = [0] + [n[1]] * 11
    off[1] = 0
    return [20] * 60, [200] * 12, lo, n, off, [round(v * 10000) for v in pts_sf], [300, 320, 360], "test"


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
    for f in ("042_edge_rule_v2.sql", "007_edge_views.sql", "015_edge_results_props.sql"):
        for s in statements(f):
            c.execute(s)
    load_fixture(c)
    return c


def load_fixture(c):
    """Fixture rows; c.execute(sql, params) with '?' placeholders (also used against Postgres)."""
    def proj(run, mode, gid, gdate, tip, asof, pk, name, pts, conf="normal", p_play=0.95):
        c.execute("insert into projections (run_id, run_kind, mode, model_version, game_id, game_date, tip_utc, asof_utc, "
                  "team, opp, is_home, player_key, player_name, p_play, confidence, proj_pts, proj_reb, proj_pra) values "
                  f"('{run}', 'live', '{mode}', 'structural-v1', '{gid}', date '{gdate}', {ts(tip)}, {ts(asof)}, 'PHI', "
                  f"'NYK', false, '{pk}', '{name}', {p_play}, '{conf}', {pts}, 5, {pts + 12})")

    def line(gid, book, market, pk, ln, o, u, at, closing=False, suspended=False):
        c.execute("insert into prop_lines (game_id, book, market, propline_player_id, player_key, line, over_price, "
                  "under_price, line_type, suspended, is_closing, fetched_at) values "
                  f"('{gid}', '{book}', '{market}', 'nba:{pk}', '{pk}', {ln}, {o if o is not None else 'null'}, "
                  f"{u if u is not None else 'null'}, 'main', {str(suspended).lower()}, {str(closing).lower()}, {ts(at)})")

    # ---- past game g0 (2026-01-09 ET, tip 00:30 UTC)
    tip0 = dt.datetime(2026, 1, 10, 0, 30, tzinfo=dt.timezone.utc)
    c.execute(f"insert into prop_events values ('g0', 'pe0', date '2026-01-09', {ts(tip0)}, 'NYK', 'PHI', {ts(tip0)})")
    c.execute(f"insert into prop_players values ('nba:1', 'Tyrese Maxey', '1', {ts(tip0)}, {ts(tip0)})")
    m_asof, p_asof = dt.datetime(2026, 1, 9, 15, 0, tzinfo=dt.timezone.utc), dt.datetime(2026, 1, 9, 22, 30, tzinfo=dt.timezone.utc)
    proj("m0", "morning", "g0", "2026-01-09", tip0, m_asof, "1", "Tyrese Maxey", 26)
    proj("p0", "pretip", "g0", "2026-01-09", tip0, p_asof, "1", "Tyrese Maxey", 27)
    h = lambda hh, mm=0, d=9: dt.datetime(2026, 1, d, hh, mm, tzinfo=dt.timezone.utc)
    line("g0", "draftkings", "pts", "1", 24.5, -110, -110, h(14))
    line("g0", "draftkings", "pts", "1", 25.5, -115, -105, h(18))
    line("g0", "draftkings", "pts", "1", 26.5, -110, -110, h(0, 10, 10), closing=True)
    line("g0", "fanduel", "pts", "1", 24.5, -105, -115, h(14, 30))
    line("g0", "fanduel", "pts", "1", 25.5, -110, -110, h(0, 10, 10), closing=True)
    line("g0", "prizepicks", "pts", "1", 24.5, 100, 100, h(14))                  # PropLine's +100 placeholders
    line("g0", "prizepicks", "pts", "1", 25.5, 100, 100, h(0, 10, 10), closing=True)
    # distribution for the pre-tip version: S(k) = P(PTS >= k), k = 20..32
    q, mx, lo, n, off, sf, m6, rc = dist(20, [0.97, 0.95, 0.92, 0.88, 0.84, 0.80, 0.72, 0.6, 0.45, 0.3, 0.2, 0.1, 0.05])
    c.execute("insert into projection_dists values ('p0', 'g0', '1', ?, ?, ?, ?, ?, ?, ?, ?)", [q, mx, lo, n, off, sf, m6, rc])
    for run in ("m0", "p0"):
        c.execute("insert into grades (run_id, game_id, player_key, run_kind, mode, game_date, played, dq_excluded, act_pts, "
                  f"graded_utc) values ('{run}', 'g0', '1', 'live', 'x', date '2026-01-09', true, false, 28, {ts(tip0)})")

    # ---- today's game g1 (relative to now)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    today = now.astimezone(ET).date().isoformat()
    tip1 = now + dt.timedelta(hours=6)
    c.execute(f"insert into prop_events values ('g1', 'pe1', date '{today}', {ts(tip1)}, 'NYK', 'PHI', {ts(now)})")
    proj("m1", "morning", "g1", today, tip1, now - dt.timedelta(hours=5), "1", "Tyrese Maxey", 21, conf="medium")
    proj("p1", "pretip", "g1", today, tip1, now - dt.timedelta(hours=1), "1", "Tyrese Maxey", 22, conf="medium", p_play=0.9)
    line("g1", "draftkings", "pts", "1", 20.5, -110, -110, now - dt.timedelta(hours=4))
    line("g1", "draftkings", "pts", "1", 21.5, -120, 100, now - dt.timedelta(hours=2))
    line("g1", "fanduel", "pts", "1", 22.5, -110, -110, now - dt.timedelta(hours=3))
    line("g1", "betmgm", "pts", "1", 21.5, -150, 120, now - dt.timedelta(hours=2))
    line("g1", "betmgm", "pts", "1", 22.5, -110, -110, now - dt.timedelta(hours=2))
    line("g1", "pinnacle", "pts", "1", 21.0, -110, -110, now - dt.timedelta(hours=2), suspended=True)
    c.execute("insert into prop_lines (game_id, book, market, propline_player_id, player_key, line, over_price, under_price, "
              f"line_type, suspended, is_closing, fetched_at) values ('g1', 'fanduel', 'pts', 'nba:99', null, 10.5, -110, -110, "
              f"'main', false, false, {ts(now)})")                       # unmapped player: never in the views
    q, mx, lo, n, off, sf, m6, rc = dist(18, [0.9, 0.8, 0.7, 0.62, 0.55, 0.45, 0.35, 0.25, 0.15])   # k = 18..26
    c.execute("insert into projection_dists values ('p1', 'g1', '1', ?, ?, ?, ?, ?, ?, ?, ?)", [q, mx, lo, n, off, sf, m6, rc])


def q(con, sql):
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


nv = lambda o, u: (lambda a, b: a / (a + b))(*(-p / (100 - p) if p < 0 else 100 / (p + 100) for p in (o, u)))
blend = lambda p, m: 0.4 * p + 0.6 * m          # sql/007 c: 40% simulation, 60% the offer's no-vig probability


def test_edges_today_board(con):
    e = {r["book"]: r for r in q(con, "select * from v_edges")}
    assert set(e) == {"draftkings", "fanduel", "betmgm", "pinnacle"}         # g0 is not today; unmapped excluded
    dk = e["draftkings"]
    assert dk["line"] == 21.5 and dk["over_price"] == -120 and dk["projection_version"] == "pre-tip"
    assert float(dk["no_vig_over"]) == pytest.approx(nv(-120, 100), abs=1e-3)
    # distribution window k = 18..26: raw P(PTS >= 22) = S(22) = 0.55, blended with DK's no-vig over
    po = blend(0.55, nv(-120, 100))
    assert float(dk["model_p_over"]) == pytest.approx(po, abs=1e-3)
    assert float(dk["model_p_under"]) == pytest.approx(1 - po, abs=1e-3) and float(dk["model_p_push"]) == 0
    assert dk["edge_type"] == "probability" and dk["model_side"] == "over"
    assert float(dk["prob_edge"]) == pytest.approx(po - nv(-120, 100), abs=1e-3) and not dk["flagged"]   # < 5 pp
    assert float(dk["proj_minus_line"]) == 0.5 and float(dk["p_play"]) == 0.9 and dk["confidence"] == "medium"
    mgm = e["betmgm"]
    assert mgm["line"] == 22.5                                                # two lines stored: main = closest to 50%
    fd = e["fanduel"]
    assert fd["model_side"] == "under" and float(fd["model_p_over"]) == pytest.approx(blend(0.45, 0.5), abs=1e-3)  # S(23)
    # best available for the model's side across books (suspended Pinnacle excluded first)
    assert dk["best_line"] == 21.5 and dk["best_book"] == "draftkings" and dk["best_price"] == -120
    assert fd["best_line"] == 22.5 and fd["best_book"] == "betmgm" and fd["best_price"] == -110
    assert e["pinnacle"]["suspended"] and not e["pinnacle"]["flagged"]


def test_line_movement(con):
    m = {(r["game_id"], r["book"]): r for r in q(con, "select * from v_line_movement")}
    dk = m[("g0", "draftkings")]
    assert dk["opening_line"] == 24.5 and dk["current_line"] == 26.5 and dk["line_status"] == "closing"
    assert dk["n_line_moves"] == 2 and dk["line_change"] == 2 and dk["opening_over_price"] == -110
    assert dk["player_name"] == "Tyrese Maxey" and dk["stat"] == "PTS"
    assert m[("g0", "fanduel")]["n_line_moves"] == 1
    assert m[("g1", "draftkings")]["line_status"] == "current" and m[("g1", "draftkings")]["n_line_moves"] == 1
    assert m[("g1", "betmgm")]["opening_line"] == 22.5


def test_flags_are_point_in_time(con):
    f = {(r["version"], r["book"]): r for r in q(con, "select * from v_edge_flags where game_id = 'g0'")}
    # morning (15:00): DK / FD 24.5 known, 18:00 move not yet; projection 26 -> +1.5 = threshold -> flagged
    assert f[("morning", "draftkings")]["flag_line"] == 24.5 and f[("morning", "draftkings")]["edge_type"] == "projection"
    assert f[("morning", "draftkings")]["edge_bucket"] == "1-1.5x"
    assert ("morning", "prizepicks") in f
    # PrizePicks at PRIZEPICKS_FAIR_ODDS (-119), edge vs its break-even (119 / 219), not the 50% of the +100 feed
    pp = f[("pre-tip", "prizepicks")]
    assert pp["flag_price"] == -119 and float(pp["flag_decimal"]) == pytest.approx(1 + 100 / 119, abs=1e-3)
    # blended toward PrizePicks' 50/50 (no vig to remove): 0.4 x S(25) + 0.6 x 0.5
    assert pp["edge_type"] == "probability" and float(pp["prob_edge"]) == pytest.approx(blend(0.80, 0.5) - 119 / 219, abs=1e-3)
    # pre-tip (22:30): DK 25.5 at -115 / -105, distribution S(26) = 0.72, blended with the no-vig over
    p = f[("pre-tip", "draftkings")]
    assert p["flag_line"] == 25.5 and p["edge_type"] == "probability" and p["model_side"] == "over"
    m = nv(-115, -105)
    assert float(p["prob_edge"]) == pytest.approx(blend(0.72, m) - m, abs=1e-3) and p["edge_bucket"] == "1.5-2x"
    assert p["closing_line"] == 26.5


def test_clv_morning(con):
    c = {r["book"]: r for r in q(con, "select * from v_clv where game_id = 'g0'")}
    assert c["draftkings"]["line_clv"] == 2 and c["draftkings"]["clv_direction"] == "toward model"
    assert float(c["draftkings"]["price_clv"]) == 0 and not c["draftkings"]["same_line"]
    assert c["fanduel"]["line_clv"] == 1
    assert float(c["prizepicks"]["price_clv"]) == 0 and c["prizepicks"]["line_clv"] == 1
    assert set(r["game_id"] for r in q(con, "select game_id from v_clv")) <= {"g0", "g1"}


def test_results_and_summary(con):
    r = {(x["version"], x["book"]): x for x in q(con, "select * from v_edge_results where game_id = 'g0'")}
    dk = r[("morning", "draftkings")]
    assert dk["actual"] == 28 and dk["result"] == "win" and float(dk["profit"]) == pytest.approx(100 / 110, abs=1e-3)
    assert r[("pre-tip", "draftkings")]["result"] == "win"
    assert float(r[("pre-tip", "draftkings")]["profit"]) == pytest.approx(100 / 115, abs=1e-3)
    assert r[("morning", "prizepicks")]["result"] == "win"
    assert float(r[("morning", "prizepicks")]["profit"]) == pytest.approx(100 / 119, abs=1e-3)   # -119, not +100
    s = {(x["dimension"], x["level"]): x for x in q(con, "select * from v_edge_summary")}
    a = s[("all", "all")]
    assert a["n"] == len([x for x in r.values()]) and a["losses"] == 0 and float(a["hit_rate"]) == 1
    assert a["n_priced"] == a["n"]                                                # PrizePicks priced at -119
    assert ("market", "pts") in s and ("book", "draftkings") in s and ("edge_bucket", "1-1.5x") in s
    assert float(s[("book", "draftkings")]["avg_line_clv"]) == pytest.approx(1.5)   # morning +2, pre-tip +1


def test_results_once_per_prop(con):
    rows = q(con, "select * from v_edge_results_props where game_id = 'g0'")
    raw = q(con, "select * from v_edge_results where game_id = 'g0'")
    best = [r for r in rows if r["scope"] == "best"]
    assert len(best) == len({r["version"] for r in raw})                       # one prop: one row per version
    final = [r for r in best if r["is_final"]]
    assert len(final) == 1 and final[0]["version"] == "morning"                # counted once, the morning call
    dec = lambda p: 1 + 100 / -p if p < 0 else 1 + p / 100
    for b in best:   # a real book before PrizePicks, then the biggest edge, then the better price
        cands = [r for r in raw if r["version"] == b["version"] and r["book"] != "prizepicks"]
        top = max(cands, key=lambda r: (float(r["edge_ratio"]), dec(r["flag_price"])))
        assert b["book"] == top["book"] and b["flag_line"] == top["flag_line"] and b["book_count"] == len(
            [r for r in raw if r["version"] == b["version"]])
    m = next(b for b in best if b["version"] == "morning")
    assert m["book"] == "fanduel" and m["is_final"]                             # 24.5 at -105 beats DK's 24.5 at -110
    per_book = [r for r in rows if r["scope"] == "prizepicks"]
    assert len(per_book) == len([r for r in raw if r["book"] == "prizepicks"]) and sum(r["is_final"] for r in per_book) == 1
    assert all(r["book"] == "prizepicks" and r["book_count"] == 1 for r in per_book)


def test_projection_edges_off_from_monte_carlo_switch():
    """From 2026-11-08 a prop without a distribution (projection-gap edge) is never flagged (user 2026-11-12)."""
    c = duckdb.connect()
    for f in ("001_backfill_schema.sql", "002_daily_pipeline.sql", "003_dashboard_views.sql", "004_prop_lines.sql",
              "005_prop_prune.sql"):
        for st in statements(f):
            c.execute(st)
    c.execute("alter table prop_lines add column change_kind text")
    c.execute(PROJECTION_DISTS)
    for f in ("042_edge_rule_v2.sql", "007_edge_views.sql"):
        for st in statements(f):
            c.execute(st)
    tip = "timestamptz '2026-11-13 00:30:00+00'"
    for gdate, gid in (("2026-11-07", "old"), ("2026-11-12", "new")):
        c.execute(f"insert into prop_events values ('{gid}', 'pe_{gid}', date '{gdate}', {tip}, 'NYK', 'PHI', {tip})")
        c.execute("insert into projections (run_id, run_kind, mode, model_version, game_id, game_date, tip_utc, asof_utc, "
                  "team, opp, is_home, player_key, player_name, p_play, confidence, proj_pts) values "
                  f"('r_{gid}', 'live', 'morning', 'x', '{gid}', date '{gdate}', {tip}, timestamptz '2026-11-12 15:00:00+00', "
                  "'PHI', 'NYK', false, '1', 'P', 0.95, 'normal', 32)")
        c.execute("insert into prop_lines (game_id, book, market, propline_player_id, player_key, line, over_price, under_price, "
                  f"line_type, suspended, is_closing, fetched_at) values ('{gid}', 'draftkings', 'pts', 'nba:1', '1', 24.5, "
                  "-110, -110, 'main', false, false, timestamptz '2026-11-12 14:00:00+00')")
    r = {x[0]: x[1:] for x in c.execute("select game_id, edge_type, edge_ratio, flagged from edge_calc where purpose = 'flag'").fetchall()}
    assert r["old"][0] == "projection" and r["old"][2] is True                 # history keeps its projection edges
    assert r["new"][0] == "projection" and r["new"][1] is None and r["new"][2] is False


def _v2_db(day: str = "2026-11-20"):
    c = duckdb.connect()
    for f in ("001_backfill_schema.sql", "002_daily_pipeline.sql", "003_dashboard_views.sql", "004_prop_lines.sql",
              "005_prop_prune.sql"):
        for st in statements(f):
            c.execute(st)
    c.execute("alter table prop_lines add column change_kind text")
    c.execute(PROJECTION_DISTS)
    for f in ("042_edge_rule_v2.sql", "007_edge_views.sql"):
        for st in statements(f):
            c.execute(st)
    nxt = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    tip = f"timestamptz '{nxt} 00:30:00+00'"
    c.execute(f"insert into prop_events values ('v2g', 'pe_v2', date '{day}', {tip}, 'NYK', 'PHI', {tip})")
    c.execute("insert into projections (run_id, run_kind, mode, model_version, game_id, game_date, tip_utc, asof_utc, team, opp, "
              "is_home, player_key, player_name, p_play, confidence, proj_pts, proj_reb) values ('rv2', 'live', 'morning', 'x', "
              f"'v2g', date '{day}', {tip}, timestamptz '{day} 15:00:00+00', 'PHI', 'NYK', false, '1', 'P', 0.95, "
              "'normal', 27, 6)")
    # distribution: PTS P(X >= 25) = 0.85 (window k = 24, 25), REB P(X >= 6) = 0.52 (window k = 6)
    lo, n = [0] * 12, [0] * 12
    lo[1], n[1], lo[2], n[2] = 24, 2, 6, 1
    off = [0, 0, 2] + [3] * 9
    c.execute("insert into projection_dists values ('rv2', 'v2g', '1', ?, ?, ?, ?, ?, ?, ?, 'test')",
              [[20] * 60, [200] * 12, lo, n, off, [8800, 8500, 5200], [300, 320, 360]])
    for book, mk, ln, o, u in (("draftkings", "pts", 24.5, -110, -110), ("fanduel", "pts", 24.5, -115, -105),
                               ("pinnacle", "pts", 24.5, 105, -125), ("prizepicks", "pts", 24.5, 100, 100),
                               ("draftkings", "reb", 5.5, -110, -110), ("fanduel", "reb", 5.5, -110, -110),
                               ("fliff", "pts", 24.5, 150, -200)):
        c.execute("insert into prop_lines (game_id, book, market, propline_player_id, player_key, line, over_price, under_price, "
                  f"line_type, suspended, is_closing, fetched_at) values ('v2g', '{book}', '{mk}', 'nba:1', '1', {ln}, {o}, {u}, "
                  f"'main', false, false, timestamptz '{day} 14:00:00+00')")
    return c


def test_edge_rule_v2():
    """sql/042 v2: consensus fair P + shrunk, centered sim gap; EV at the offer's price; no Pinnacle bets; 1 per player-game;
    off until edge_rule_config.live_from (v1 untouched), then flags / probabilities / strength follow v2."""
    import math
    c = _v2_db()
    q = ("select book, market, edge_rule, flagged, best_play, model_side, p_over, v2_ev, v2_flag, v2_flag_best, v2_rank, "
         "edge_ratio, v2_pe from edge_calc where purpose = 'flag' order by market, book")
    rows = {(r[1], r[0]): r for r in c.execute(q).fetchall()}
    assert {r[2] for r in rows.values()} == {"v1"}                    # live_from null: the v1 rule everywhere
    nv = lambda o, u: (lambda a, b: a / (a + b))(*(100 / (x + 100) if x > 0 else -x / (100 - x) for x in (o, u)))
    lg = lambda p: math.log(p / (1 - p))
    fair = (nv(-110, -110) + nv(-115, -105) + nv(105, -125)) / 3      # sc is the same for every book (same line)
    pe = 1 / (1 + math.exp(-(lg(fair) + 0.2135 * 0.75 * (lg(0.85) - lg(fair) + 0.1682))))
    dk = rows[("pts", "draftkings")]
    assert dk[12] == pytest.approx(pe, abs=1e-6)
    assert dk[7] == pytest.approx(pe * (1 + 100 / 110) - 1, abs=1e-6)  # EV over at -110
    assert rows[("pts", "pinnacle")][8] is False                       # Pinnacle: reference price only
    assert dk[10] == 1 and rows[("reb", "draftkings")][10] == 2         # player's top prop = PTS (higher EV)
    assert rows[("reb", "draftkings")][8] is False
    c.execute("update edge_rule_config set live_from = date '2026-11-19'")
    rows = {(r[1], r[0]): r for r in c.execute(q).fetchall()}
    dk = rows[("pts", "draftkings")]
    assert dk[2] == "v2" and dk[5] == "over" and dk[6] == pytest.approx(pe, abs=1e-6)   # half line: no push
    assert dk[3] is (dk[7] >= 0.03 or dk[9]) and dk[11] == pytest.approx(dk[7] / 0.03, abs=1e-6)
    assert dk[3] is True and dk[7] > 0.05 and dk[4] is True                          # EV ~8.7%: edge + best play
    assert rows[("pts", "pinnacle")][3] is False and rows[("reb", "draftkings")][3] is False
    fl = rows[("pts", "fliff")]                                         # Fliff: shown, never in the consensus or flagged
    assert fl[12] == pytest.approx(pe, abs=1e-6) and fl[7] > 0.3 and fl[3] is False and fl[8] is False


def test_dfs_clv_from_sportsbook_consensus():
    """sql/044 + 015: a PrizePicks pick (no real prices) gets CLV from the sportsbook consensus at its line (books with
    that line at flag time and at close, paired), else from PrizePicks' goblin / demon on that line (over side's type)."""
    c = _v2_db("2026-11-15")
    for st in DFS_CLV:
        c.execute(st)
    for f in ("010_closing_fallback.sql", "015_edge_results_props.sql"):
        for st in statements(f):
            c.execute(st)
    c.execute("update edge_rule_config set live_from = date '2026-11-08'")
    close = "timestamptz '2026-11-16 00:10:00+00'"
    for book, o, u in (("draftkings", -130, 100), ("fanduel", -125, -105), ("pinnacle", -110, -110), ("prizepicks", 100, 100)):
        c.execute("insert into prop_lines (game_id, book, market, propline_player_id, player_key, line, over_price, under_price, "
                  f"line_type, suspended, is_closing, fetched_at) values ('v2g', '{book}', 'pts', 'nba:1', '1', 24.5, {o}, {u}, "
                  f"'main', false, true, {close})")
    pp = ("select model_side, line_clv, price_clv, clv_basis, cons_books, cons_flag_nv, cons_close_nv from v_edge_results_props "
          "where scope = 'prizepicks' and market = 'pts'")
    side, l_clv, p_clv, basis, n, f_nv, c_nv = c.execute(pp).fetchone()
    nv = lambda o, u: (lambda a, b: a / (a + b))(*(100 / (x + 100) if x > 0 else -x / (100 - x) for x in (o, u)))
    assert side == "over" and l_clv == 0 and basis == "consensus" and n == 3
    flag = [nv(-110, -110), nv(-115, -105), nv(105, -125)]
    shut = [nv(-130, 100), nv(-125, -105), nv(-110, -110)]
    assert float(f_nv) == pytest.approx(sum(flag) / 3, abs=1e-4)
    assert float(c_nv) == pytest.approx(sum(shut) / 3, abs=1e-4)
    assert float(p_clv) == pytest.approx(sum(shut) / 3 - 119 / 219, abs=1e-3)      # closing fair P vs the -119 break-even
    # books closed at 25.5: their prices are moved to our 24.5 with the simulated shape (S(25) = 0.85, S(26) = 0 -> 0.02)
    c.execute("update prop_lines set line = 25.5 where is_closing and book <> 'prizepicks'")
    side, l_clv, p_clv, basis, n, _, c_nv = c.execute(pp).fetchone()
    fair = min(max(0.85 + sum(x - 0.02 for x in shut) / 3, 0.02), 0.98)
    assert basis == "consensus" and n == 3 and float(c_nv) == pytest.approx(fair, abs=1e-4)
    # no sportsbook at close at all -> PrizePicks' variant: over 24.5 became a demon = market moved to the under
    c.execute("delete from prop_lines where is_closing and book <> 'prizepicks'")
    c.execute("insert into prop_alt_lines (game_id, book, market, kind, variant, player_key, line, over_price, under_price, "
              "fetched_at) values ('v2g', 'prizepicks', 'pts', 'alternate', 'demon', '1', 24.5, 100, 100, "
              "timestamptz '2026-11-15 20:00:00+00')")
    side, l_clv, p_clv, basis, n, _, _ = c.execute(pp).fetchone()
    assert basis == "pp_variant" and l_clv == 0 and float(p_clv) == pytest.approx(-0.001) and n == 0
    sb = c.execute("select clv_basis from v_edge_results_props where scope = 'draftkings' and market = 'pts'").fetchone()
    assert sb[0] is None                                                   # sportsbook rows unchanged
