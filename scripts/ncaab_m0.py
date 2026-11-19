"""NCAAM M0 report: data coverage + quality and the market benchmark the model must beat.
    python -m scripts.ncaab_m0  -> reports/ncaab_m0_data.md"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    x = pd.read_parquet(ROOT / "data" / "ncaab" / "games_model.parquet")
    md = ["# NCAAM M0: data audit and market benchmark (2026-11-19)\n",
          "Source: Supabase ncaab_games / ncaab_team_games / ncaab_lines_hist (nbaprops/ncaab/dataset.py). Season = ESPN "
          "year (2026 = 2025-26; 2027 = this season). Lines: real sportsbooks only (prediction sites teamrankings, numberfire, "
          "accuscore, betegy excluded), median across books; mostly closing, untimestamped (same known leak as NBA history).\n"]
    rows = []
    for s, g in x.groupby("season"):
        d = g[g.d1]
        rows.append({"season": s, "final games": len(g), "D1 v D1": len(d), "box ok %": round(100 * d.box_ok.mean(), 1),
                     "spread %": round(100 * d.spread.notna().mean(), 1), "total %": round(100 * d.total_line.notna().mean(), 1),
                     "opening %": round(100 * d.open_spread.notna().mean(), 1), "median books": d.n_books.median(),
                     "consensus only %": round(100 * d.consensus_only.fillna(False).astype(bool).mean(), 1),
                     "neutral %": round(100 * d.neutral_site.fillna(False).astype(bool).mean(), 1),
                     "poss/40": round(d.poss.mean(), 1)})
    md += ["\n## Coverage (D1 vs D1)\n\n", pd.DataFrame(rows).to_string(index=False), "\n"]
    # market benchmark
    b = []
    for s, g in x[x.d1 & x.spread.notna()].groupby("season"):
        r = g.margin + g.spread                                # > 0 home covers
        rt = g.total_pts - g.total_line
        o = g[g.open_spread.notna()]
        ro = o.margin + o.open_spread
        hw = g[g.margin != 0]
        p_home = norm.cdf(-hw.spread / r.std())
        b.append({"season": s, "games": len(g), "spread MAE": round(np.abs(r).mean(), 2), "margin SD vs spread": round(r.std(), 2),
                  "home cover %": round(100 * (r > 0).sum() / (r != 0).sum(), 1),
                  "open spread MAE": round(np.abs(ro).mean(), 2) if len(o) else None,
                  "close better than open by": round(np.abs(ro).mean() - np.abs(o.margin + o.spread).mean(), 3) if len(o) else None,
                  "total MAE": round(np.abs(rt).mean(), 2), "total SD": round(rt.std(), 2),
                  "over %": round(100 * (rt > 0).sum() / (rt != 0).sum(), 1),
                  "win-prob Brier (spread->normal)": round(((p_home - (hw.margin > 0)) ** 2).mean(), 4)})
    md += ["\n## Market benchmark (closing consensus vs results, D1 vs D1)\n\n",
           "The model has to beat these numbers (or find spots where it does) to have an edge.\n\n",
           pd.DataFrame(b).to_string(index=False), "\n"]
    # this season
    c = x[(x.season == x.season.max()) & x.d1]
    md.append(f"\n## This season so far\n{len(c)} D1 v D1 finals through {c.game_date.max()}, {int(c.spread.notna().sum())} with a line.\n")
    # sigma by spread size (for spread -> moneyline)
    y = x[x.d1 & x.spread.notna()].copy()
    y["r"] = y.margin + y.spread
    y["sb"] = pd.cut(y.spread.abs(), [-0.1, 3, 7, 12, 20, 60])
    md += ["\n## Margin SD around the spread, by spread size\n\n",
           y.groupby("sb", observed=True).r.agg(["size", "std"]).round(2).to_string(), "\n"]
    out = ROOT / "reports" / "ncaab_m0_data.md"
    out.write_text("".join(md), encoding="utf-8")
    print("".join(md))


if __name__ == "__main__":
    main()
