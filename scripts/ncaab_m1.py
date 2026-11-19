"""NCAAM M1: tune the ratings baseline on 2020 + 2022, then one-shot tests 2023-2026 + this season (docs/NCAAB_MODEL_PLAN.md).
    python -m scripts.ncaab_m1 tune      -> reference/ncaab_m1_params.json
    python -m scripts.ncaab_m1 report    -> reports/ncaab_m1_ratings.md
Objective: MAE of the predicted home margin on D1 v D1 games with a market line (tuning seasons only)."""
from __future__ import annotations

import itertools
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nbaprops.ncaab import ratings as R  # noqa: E402

TUNE, TEST = [2020, 2022], [2023, 2024, 2025, 2026, 2027]
PARAMS = ROOT / "reference" / "ncaab_m1_params.json"


def data() -> pd.DataFrame:
    return pd.read_parquet(ROOT / "data" / "ncaab" / "games_model.parquet")


def score(p: R.Params, seasons=TUNE, upto=2022) -> dict:
    x = data()
    r = R.walk(x[x.season <= upto], p, seasons)
    r = r[r.spread.notna() & r.pred_margin.notna() & r.total_line.notna()]
    return {"p": p.__dict__, "mae": float(np.abs(r.margin - r.pred_margin).mean()),
            "tot_mae": float(np.abs(r.total_pts - r.pred_total).mean()), "n": len(r)}


def tune() -> None:
    grid = [R.Params(hl=hl, lam=lam, lam_p=lam, carry=c, carry_p=0.8)
            for hl, lam, c in itertools.product([30, 45, 60, 90, 150, np.inf], [2, 4, 8, 16], [0.5, 0.7, 0.85])]
    with ProcessPoolExecutor(6) as ex:
        res = list(ex.map(score, grid))
    res.sort(key=lambda r: r["mae"])
    for r in res[:10]:
        print(round(r["mae"], 3), round(r["tot_mae"], 3), r["p"])
    best = R.Params(**res[0]["p"])
    # tempo prior: second pass on the totals objective
    grid2 = [R.Params(hl=best.hl, lam=best.lam, carry=best.carry, lam_p=lp, carry_p=cp)
             for lp, cp in itertools.product([2, 4, 8, 16], [0.6, 0.8, 0.95])]
    with ProcessPoolExecutor(6) as ex:
        res2 = list(ex.map(score, grid2))
    res2.sort(key=lambda r: r["tot_mae"])
    for r in res2[:5]:
        print("tempo", round(r["mae"], 3), round(r["tot_mae"], 3), r["p"])
    PARAMS.write_text(json.dumps({"params": res2[0]["p"], "tune_seasons": TUNE, "tune_mae": res2[0]["mae"],
                                  "tune_total_mae": res2[0]["tot_mae"], "grid_top": res[:5]}, indent=1, default=float))


def report() -> None:
    cfg = json.loads(PARAMS.read_text())
    p = R.Params(**cfg["params"])
    x = data()
    r = R.walk(x, p)
    r.to_parquet(ROOT / "data" / "ncaab" / "m1_preds.parquet")
    r = r[r.pred_margin.notna() & (r.n_fit_games > 0)]
    m = r[r.spread.notna() & r.total_line.notna()].copy()
    m["mkt_err"] = m.margin + m.spread; m["mod_err"] = m.margin - m.pred_margin
    m["gap"] = m.pred_margin + m.spread                    # model margin - market margin (home)
    m["month"] = pd.to_datetime(m.game_date).dt.month.map({11: "Nov", 12: "Dec", 1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr"})

    def row(g):
        y = g.margin; mk = -g.spread
        # does the model add information beyond the closing line? OLS: margin - mk = b * (pred - mk)
        d = g.pred_margin - mk
        b = float((d * (y - mk)).sum() / (d * d).sum()) if (d * d).sum() > 0 else np.nan
        return pd.Series({"games": len(g), "model MAE": np.abs(g.mod_err).mean(), "market MAE": np.abs(g.mkt_err).mean(),
                          "model total MAE": np.abs(g.total_pts - g.pred_total).mean(),
                          "market total MAE": np.abs(g.total_pts - g.total_line).mean(),
                          "|model - market|": np.abs(g.gap).mean(), "weight on model gap": b,
                          "home bias model": g.mod_err.mean()})
    by_season = m.groupby("season").apply(row).round(3)
    by_month = m[m.season.isin(TEST[:-1])].groupby("month").apply(row).round(3)
    # opening lines (2024-26 + this season): model vs the open, does the close move toward the model?
    o = m[m.open_spread.notna()].copy()
    o["move"] = (-o.spread) - (-o.open_spread)              # close - open (home margin terms)
    o["gap_open"] = o.pred_margin + o.open_spread
    def mv(g):
        big = g[np.abs(g.gap_open) >= 3]
        same = np.sign(big.move) == np.sign(big.gap_open)
        moved = big.move != 0
        ats = big[(big.margin + big.open_spread) != 0]
        win = np.sign(ats.margin + ats.open_spread) == np.sign(ats.gap_open)
        return pd.Series({"games": len(g), "corr(gap vs open, line move)": np.corrcoef(g.gap_open, g.move)[0, 1],
                          "gap >= 3 games": len(big), "line moved toward model %": 100 * same[moved].mean(),
                          "ATS at the open (gap >= 3) %": 100 * win.mean()})
    by_open = o.groupby("season").apply(mv).round(3)
    md = ["# NCAAM M1: ratings baseline (2026-11-19)\n\n",
          "Point-in-time opponent-adjusted efficiency + tempo (nbaprops/ncaab/ratings.py; ridge least squares with recency "
          "decay and a regressed last-season prior; ratings for a date use earlier dates only). Tuned on "
          f"{TUNE} (margin MAE), parameters `{cfg['params']}`. D1 v D1 games with a market line; lines are mostly closing.\n\n",
          "## By season (2020, 2022 = tuning; 2023-2026 one-shot tests; 2027 = this season so far)\n\n```\n",
          by_season.to_string(), "\n```\n\n'weight on model gap' = how much of (model - closing line) shows up in the result "
          "(0 = the model adds nothing beyond the close, 1 = trust the model fully).\n\n",
          "## Test seasons 2023-2026 by month\n\n```\n", by_month.to_string(), "\n```\n\n",
          "## Against the OPENING line (2024+)\n\n```\n", by_open.to_string(), "\n```\n"]
    out = ROOT / "reports" / "ncaab_m1_ratings.md"
    out.write_text("".join(md), encoding="utf-8")
    print("".join(md))


if __name__ == "__main__":
    {"tune": tune, "report": report}[sys.argv[1]]()
