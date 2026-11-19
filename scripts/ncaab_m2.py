"""NCAAM M2: ratings (+ roster prior / team HCA if they won in tuning) -> point-in-time features -> LightGBM residual
models for margin and total, walk-forward by season (train on 2020 .. S-1, test S), + spread -> moneyline via a normal
CDF with a fitted sigma. Rounds tuned on 2022 (train 2020-21) only.
    python -m scripts.ncaab_m2 [--ratings reference/ncaab_m2_ratings.json]  -> reports/ncaab_m2.md
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nbaprops.ncaab import features as F  # noqa: E402
from nbaprops.ncaab import ratings as R  # noqa: E402

TRAIN0, TESTS = 2020, [2023, 2024, 2025, 2026, 2027]
LGB = dict(objective="huber", alpha=12.0, learning_rate=0.03, num_leaves=15, min_data_in_leaf=300,
           feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=10.0, verbose=-1, seed=7)


def feat_cols(x: pd.DataFrame) -> list[str]:
    base = ["pred_margin", "pred_total", "pred_poss", "pred_eff_h", "pred_eff_a", "n_fit_games", "home_miles", "away_miles",
            "home_elev_gain", "away_elev_gain", "home_east", "away_east", "venue_elev", "month", "post", "neutral", "conf"]
    side = [c for c in x.columns if c.startswith(("h_f_", "a_f_")) or c in ("h_colley", "a_colley", "h_rp", "a_rp", "h_tin", "a_tin")]
    return base + side


def fit_predict(tr, te, cols, target, rounds):
    m = lgb.train(LGB, lgb.Dataset(tr[cols], tr[target]), num_boost_round=rounds)
    return m.predict(te[cols]), m


def tune_rounds(x, cols, target):
    tr, va = x[x.season.between(TRAIN0, 2021)], x[x.season == 2022]
    m = lgb.train(LGB, lgb.Dataset(tr[cols], tr[target]), num_boost_round=1500,
                  valid_sets=[lgb.Dataset(va[cols], va[target])], callbacks=[lgb.early_stopping(100, verbose=False)])
    return max(m.best_iteration, 50)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratings", default=str(ROOT / "reference" / "ncaab_m2_ratings.json"))
    a = ap.parse_args()
    rp = json.loads(Path(a.ratings).read_text())["params"]
    p = R.Params(**rp)
    games = pd.read_parquet(ROOT / "data" / "ncaab" / "games_model.parquet")
    ro = pd.read_pickle(ROOT / "data" / "ncaab" / "roster_features.pkl")
    preds = R.walk(games, p, roster=ro)
    x = F.build(preds, ro)
    x = x[x.pred_margin.notna() & (x.season >= TRAIN0)].reset_index(drop=True)
    x["res_m"] = x.margin - x.pred_margin
    x["res_t"] = x.total_pts - x.pred_total
    cols = feat_cols(x)
    fit_rows = x.box_ok.fillna(False).astype(bool)
    rounds = {t: tune_rounds(x[fit_rows], cols, t) for t in ("res_m", "res_t")}
    print("rounds", rounds)
    x["lgb_m"] = np.nan; x["lgb_t"] = np.nan
    imp = {}
    for S in TESTS:
        tr = x[fit_rows & x.season.between(TRAIN0, S - 1)]
        te = x.season == S
        if not te.any():
            continue
        pm, mm = fit_predict(tr, x[te], cols, "res_m", rounds["res_m"])
        pt, _ = fit_predict(tr, x[te], cols, "res_t", rounds["res_t"])
        x.loc[te, "lgb_m"] = x.loc[te, "pred_margin"] + pm
        x.loc[te, "lgb_t"] = x.loc[te, "pred_total"] + pt
        imp[S] = pd.Series(mm.feature_importance("gain"), cols).sort_values(ascending=False).head(12)
    x.to_parquet(ROOT / "data" / "ncaab" / "m2_preds.parquet")
    # sigma for spread -> win probability: residual SD on training seasons
    tr = x[x.season.between(TRAIN0, 2022)]
    sigma = float((tr.margin - tr.pred_margin).std())
    t = x[x.season.isin(TESTS) & x.spread.notna() & x.total_line.notna() & x.lgb_m.notna()].copy()

    def row(g):
        mk = -g.spread
        out = {"games": len(g), "M1-style ratings MAE": np.abs(g.margin - g.pred_margin).mean(),
               "M2 MAE": np.abs(g.margin - g.lgb_m).mean(), "market MAE": np.abs(g.margin - mk).mean(),
               "M2 total MAE": np.abs(g.total_pts - g.lgb_t).mean(), "market total MAE": np.abs(g.total_pts - g.total_line).mean()}
        d = g.lgb_m - mk
        out["weight on M2 gap vs close"] = float((d * (g.margin - mk)).sum() / (d * d).sum())
        dt = g.lgb_t - g.total_line
        out["weight on total gap vs close"] = float((dt * (g.total_pts - g.total_line)).sum() / (dt * dt).sum())
        hw = g[g.margin != 0]
        out["win Brier M2"] = float(((norm.cdf(hw.lgb_m / sigma) - (hw.margin > 0)) ** 2).mean())
        out["win Brier market"] = float(((norm.cdf(-hw.spread / sigma) - (hw.margin > 0)) ** 2).mean())
        return pd.Series(out)
    t["mon"] = pd.to_datetime(t.game_date).dt.month
    by_season = t.groupby("season").apply(row).round(3)
    by_month = t[t.season < 2027].groupby("mon").apply(row).round(3)
    o = t[t.open_spread.notna()].copy()
    o["move"] = o.open_spread - o.spread                   # home margin terms: close - open
    o["gap_open"] = o.lgb_m + o.open_spread
    o["tmove"] = o.total_line - o.open_total
    o["tgap_open"] = o.lgb_t - o.open_total

    def mv(g, gap, move, res, thr):
        big = g[np.abs(g[gap]) >= thr]
        moved = big[big[move] != 0]
        ats = big[big[res] != 0]
        return (len(big), 100 * (np.sign(moved[move]) == np.sign(moved[gap])).mean(),
                100 * (np.sign(ats[res]) == np.sign(ats[gap])).mean())
    rows = []
    o["res_open"] = o.margin + o.open_spread
    o["tres_open"] = o.total_pts - o.open_total
    for s, g in o.groupby("season"):
        for thr in (2, 3, 4, 6):
            n, tow, ats = mv(g, "gap_open", "move", "res_open", thr)
            tn, ttow, tats = mv(g, "tgap_open", "tmove", "tres_open", thr)
            rows.append({"season": s, "gap >=": thr, "spread bets": n, "line moved our way %": round(tow, 1),
                         "ATS at open %": round(ats, 1), "total bets": tn, "total moved our way %": round(ttow, 1),
                         "O/U at open %": round(tats, 1)})
    opn = pd.DataFrame(rows)
    md = ["# NCAAM M2: features + LightGBM residual model (2026-11-19)\n\n",
          f"Ratings params: `{rp}`. LightGBM (huber) on point-in-time features, residual of the ratings margin / total, "
          f"walk-forward by season (train {TRAIN0}..S-1). Rounds tuned on 2022: {rounds}. Win-prob sigma {sigma:.2f}.\n\n",
          "## Test seasons (D1 v D1 with lines; closing lines)\n\n```\n", by_season.to_string(), "\n```\n\n",
          "## By month, 2023-2026\n\n```\n", by_month.to_string(), "\n```\n\n",
          "## Against the OPENING number (2024+; bets where |model - open| >= gap)\n\n```\n", opn.to_string(index=False), "\n```\n\n",
          "## Top features (gain), margin model\n\n```\n",
          pd.DataFrame({k: v.round(0) for k, v in imp.items()}).fillna("").to_string(), "\n```\n"]
    (ROOT / "reports" / "ncaab_m2.md").write_text("".join(md), encoding="utf-8")
    print("".join(md))


if __name__ == "__main__":
    main()
