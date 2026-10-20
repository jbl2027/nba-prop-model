"""sql/008 on DuckDB: rows written by sim_live.rows -> v_prop_probs / v_projection_dists match the CDF they came from."""
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nbaprops import simulate as sim
from nbaprops.pipeline import sim_live

duckdb = pytest.importorskip("duckdb")
SQL = Path(__file__).resolve().parents[1] / "sql"


def statements(name):
    text = re.sub(r"--[^\n]*", "", (SQL / name).read_text(encoding="utf-8"))
    for s in text.split(";"):
        s = s.strip()
        low = s.lower()
        if not s or "function" in low or low.startswith(("alter", "revoke", "grant", "create index", "insert into storage")):
            continue
        yield re.sub(r"references \w+ \(\w+\)", "", s).replace("jsonb", "varchar")


def fake_draws(rng, n=4000):
    """Two players' draws (rows x n) for every stat."""
    d = {s: rng.poisson(lam, (2, n)).astype(np.int32) for s, lam in
         (("min", 30), ("pts", 21), ("reb", 7), ("ast", 5), ("fg3m", 2), ("stl", 1), ("blk", 0.6), ("tov", 2))}
    d["pts"][1] = 0                                     # degenerate row: always 0
    d.update(pra=d["pts"] + d["reb"] + d["ast"], pr=d["pts"] + d["reb"], pa=d["pts"] + d["ast"], ra=d["reb"] + d["ast"])
    return d


@pytest.fixture(scope="module")
def setup():
    rng = np.random.default_rng(3)
    d = fake_draws(rng)
    cal = {"source": "test", "c_lo": 1.0, "c_hi": 1.0, "knots": None, "maps": {}}
    sm = sim_live.summarize_cdf(d, cal)
    dists = pd.DataFrame({k: list(v) for k, v in sm.items()}, index=[0, 1])
    dists["m6"], dists["recal"] = [[300, 320, 360]] * 2, "test"
    out = pd.DataFrame({"game_id": ["g1", "g1"], "player_key": ["1", "2"], "p_play": [0.9, 1.0]})
    rows = sim_live.rows(dists, out, {"run_id": "r1"})
    c = duckdb.connect()
    for f in ("001_backfill_schema.sql", "002_daily_pipeline.sql", "004_prop_lines.sql", "008_distributions.sql"):
        for s in statements(f):
            c.execute(s)
    for r in rows.itertuples(index=False):
        c.execute("insert into projection_dists values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  [r.run_id, r.game_id, r.player_key, r.q, r.mean_x10, r.sf_lo, r.sf_n, r.sf_off, r.sf, r.m6_x10, r.recal])
    for pk in ("1", "2"):
        c.execute("insert into projections (run_id, run_kind, mode, model_version, game_id, game_date, tip_utc, asof_utc, "
                  "team, opp, is_home, player_key, p_play, confidence) values ('r1', 'live', 'pretip', 'v', 'g1', date '2026-10-20', "
                  "timestamptz '2026-10-20 23:30:00+00', timestamptz '2026-10-20 21:30:00+00', 'PHI', 'NYK', false, ?, 0.9, 'normal')", [pk])
    lines = [("1", "pts", 20.5), ("1", "pts", 21.0), ("1", "reb", 6.5), ("1", "pra", 70.5), ("1", "fg3m", 0.5),
             ("2", "pts", 0.5), ("2", "ast", 4.0)]
    for pk, mk, ln in lines:
        c.execute("insert into prop_lines (game_id, book, market, propline_player_id, player_key, line, line_type, "
                  "suspended, is_closing, fetched_at) values ('g1', 'fanduel', ?, 'nba:x', ?, ?, 'main', false, false, "
                  "timestamptz '2026-10-20 22:00:00+00')", [mk, pk, ln])
    return c, d, lines


def exact(d, pk, market, line):
    x = d[market][int(pk) - 1].astype(float)
    over = np.mean(x > line)
    push = np.mean(x == line) if line == int(line) else 0.0
    return over, push, 1 - over - push


def test_prop_probs_match_cdf(setup):
    c, d, lines = setup
    got = c.execute("select player_key, market, line, p_over, p_push, p_under, dist_run_id from v_prop_probs").fetchall()
    assert len(got) == len(lines)
    for pk, mk, ln, po, pp, pu, run in got:
        eo, ep, eu = exact(d, pk, mk, ln)
        assert run == "r1"
        # survival window clipped at 0.1% / 99.9%, stored in basis points
        assert abs(po - eo) <= 0.0011 and abs(pp - ep) <= 0.0021 and abs(pu - eu) <= 0.0021, (pk, mk, ln)
        assert abs(po + pp + pu - 1) < 1e-9


def test_long_view_quantiles(setup):
    c, d, _ = setup
    r = c.execute("select p10, p50, p90, mean from v_projection_dists where player_key = '1' and stat = 'pts'").fetchone()
    x = d["pts"][0]
    assert r[1] == int(np.argmax(np.cumsum(np.bincount(x)) / len(x) >= 0.5))
    assert r[0] <= r[1] <= r[2] and abs(r[3] - x.mean()) < 0.06
