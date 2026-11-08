"""M8 go-live check through the REAL edge SQL (2026-11-07): load the season replay's morning projections (C: no
distributions -> projection edges; D: with projection_dists -> sql/007's blended probability edges) plus our stored
prop lines and events into DuckDB with the real CREATE statements from sql/001-005, 007 and 015, then read
v_edge_results_props exactly as the Edge Results page does (scope 'best', is_final = morning).

    python -m scripts.m8_sql_check --start 2026-10-25 --end 2026-11-06      (after scripts.m8_replay)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import duckdb
import pandas as pd

from scripts import m8_replay as m
from scripts import season_replay as sr
from tests.test_edge_views import PROJECTION_DISTS, statements

ROOT = Path(__file__).resolve().parents[1]


def build(proj: pd.DataFrame, dists: pd.DataFrame | None, lines: pd.DataFrame, events: pd.DataFrame,
          grades: pd.DataFrame) -> duckdb.DuckDBPyConnection:
    c = duckdb.connect()
    for f in ("001_backfill_schema.sql", "002_daily_pipeline.sql", "003_dashboard_views.sql", "004_prop_lines.sql",
              "005_prop_prune.sql"):
        for s in statements(f):
            c.execute(s)
    c.execute("alter table prop_lines add column change_kind text")
    c.execute(PROJECTION_DISTS)
    for f in ("007_edge_views.sql", "015_edge_results_props.sql"):
        for s in statements(f):
            c.execute(s)
    cols = lambda t: [r[0] for r in c.execute(f"describe {t}").fetchall()]
    for t, df in (("projections", proj.assign(run_kind="live")), ("prop_lines", lines), ("prop_events", events),
                  ("grades", grades.assign(run_kind="live"))):
        df = df[[x for x in df.columns if x in cols(t)]]
        c.register("df", df)
        c.execute(f"insert into {t} by name select * from df")
        c.unregister("df")
    if dists is not None and len(dists):
        d = dists.copy()
        for col in ("q", "mean_x10", "sf_lo", "sf_n", "sf_off", "sf", "m6_x10"):
            d[col] = d[col].map(lambda v: json.loads(v) if isinstance(v, str) else (list(v) if v is not None else None))
        c.register("df", d[cols("projection_dists")])
        c.execute("insert into projection_dists by name select * from df")
        c.unregister("df")
    return c


def summary(c: duckdb.DuckDBPyConnection) -> tuple[str, pd.DataFrame]:
    r = c.execute("select game_date, result, profit, edge_type, book, flag_price, line_clv, price_clv "
                  "from v_edge_results_props where scope = 'best' and is_final").df()
    r = r[r["result"].isin(["win", "loss", "push"])]
    w, l = (r["result"] == "win").sum(), (r["result"] == "loss").sum()
    clv = r["line_clv"].fillna(0).astype(float) + r["price_clv"].fillna(0).astype(float)
    beat = (clv > 0).sum() / max((clv != 0).sum(), 1) * 100
    return (f"| {len(r):,} | {w}-{l} ({w / max(w + l, 1) * 100:.1f}%) | {r['profit'].sum():+.1f}u "
            f"({r['profit'].sum() / max(w + l, 1) * 100:+.1f}%) | {beat:.1f}% | {r['flag_price'].median():+.0f} |"), r


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=dt.date.fromisoformat, required=True)
    ap.add_argument("--end", type=dt.date.fromisoformat, required=True)
    ap.add_argument("--out", default=str(ROOT / "data" / "season_replay"))
    a = ap.parse_args()
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from nbaprops import db
    from nbaprops.pipeline.overnight import grade
    out, days = Path(a.out), sr.dates(a.start, a.end)
    pc, pd_ = sr.load_proj(out, "C", days), sr.load_proj(out, "D", days)
    common = set(map(tuple, pc[["game_id", "player_key"]].values)) & set(map(tuple, pd_[["game_id", "player_key"]].values))
    keep = lambda p: p[[tuple(x) in common for x in p[["game_id", "player_key"]].values]]
    pc, pd_ = keep(pc), keep(pd_)
    dists = m.load(out, "D", days, "projection_dists")
    dists = dists[dists["run_id"].isin(set(pd_["run_id"]))]
    gids = sorted(set(pc["game_id"].astype(str)))
    pg = sr.actuals(gids)
    lines = pd.concat([db.select("prop_lines", "*", {"game_id": f"in.({','.join(gids[i:i + 10])})"})
                       for i in range(0, len(gids), 10)], ignore_index=True)
    events = pd.concat([db.select("prop_events", "*", {"game_id": f"in.({','.join(gids[i:i + 40])})"})
                        for i in range(0, len(gids), 40)], ignore_index=True)
    now = dt.datetime.now(dt.timezone.utc)
    rows = ["| rule (through sql/007 + 015) | props | W-L (hit %) | units (ROI) | beat the close | median price |",
            "|---|---|---|---|---|---|"]
    res = {}
    for name, p, d in (("C projection edges (live today)", pc, None), ("D M8 blended probability edges", pd_, dists)):
        con = build(p, d, lines, events, grade(p, pg, now))
        line, r = summary(con)
        res[name] = r
        rows.append(f"| {name} {line}")
    md = (f"\n## Through the real edge SQL ({days[0]} to {days[-1]}, Edge Results page method: best offer, morning)\n\n"
          + "\n".join(rows) + "\n\nPer day (units, props):\n\n| date | C | D |\n|---|---|---|\n")
    rc, rd = res.values()
    for day in sorted(set(rc["game_date"].astype(str)) | set(rd["game_date"].astype(str))):
        a_, b_ = rc[rc["game_date"].astype(str) == day], rd[rd["game_date"].astype(str) == day]
        md += f"| {day} | {a_['profit'].sum():+.1f} ({len(a_)}) | {b_['profit'].sum():+.1f} ({len(b_)}) |\n"
    with open(ROOT / "reports" / "m8_golive_2026.md", "a", encoding="utf-8") as f:
        f.write(md)
    print(md)


if __name__ == "__main__":
    main()
