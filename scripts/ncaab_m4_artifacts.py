"""NCAAM M4: freeze the live model (run on the home PC after M2/M3; re-run to refresh):
  reference/ncaab_prior_2026.json   end-of-2025-26 ratings = this season's prior (ratings.season_walk `prev`)
  reference/ncaab_lgb_margin.txt / ncaab_lgb_total.txt   LightGBM residual models trained on 2020-2026 (M2 settings)
  reference/ncaab_rules.json        M3 rule fits (a, w, sd per market, fitted on 2024-26 opens) + thresholds
    python -m scripts.ncaab_m4_artifacts"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nbaprops.ncaab import features as F  # noqa: E402
from nbaprops.ncaab import ratings as R  # noqa: E402
from scripts import ncaab_m2 as M2  # noqa: E402
from scripts import ncaab_m3 as M3  # noqa: E402

REF = ROOT / "reference"
ROUNDS = {"res_m": 146, "res_t": 147}            # M2 (tuned on 2022)


def main() -> None:
    p = R.Params(**json.loads((REF / "ncaab_m2_ratings.json").read_text())["params"])
    games = pd.read_parquet(ROOT / "data" / "ncaab" / "games_model.parquet")
    ro = pd.read_pickle(ROOT / "data" / "ncaab" / "roster_features.pkl")
    x = games[games.d1 & (games.season <= 2026)]
    prev, outs = None, []
    for s in sorted(x.season.unique()):
        pred, prev = R.season_walk(x[x.season == s], prev, p, ro[ro.season == s])
        outs.append(pred)
    clean = lambda d: {k: (float(v) if not isinstance(v, dict) else {t: float(z) for t, z in v.items()}) for k, v in d.items()}
    (REF / "ncaab_prior_2026.json").write_text(json.dumps(clean(prev)))
    preds = x.merge(pd.concat(outs), on="game_id")
    f = F.build(preds, ro)
    f = f[f.pred_margin.notna() & f.season.between(M2.TRAIN0, 2026) & f.box_ok.fillna(False).astype(bool)].copy()
    f["res_m"] = f.margin - f.pred_margin; f["res_t"] = f.total_pts - f.pred_total
    cols = M2.feat_cols(f)
    for tgt, name in (("res_m", "margin"), ("res_t", "total")):
        m = lgb.train(M2.LGB, lgb.Dataset(f[cols], f[tgt]), num_boost_round=ROUNDS[tgt])
        m.save_model(str(REF / f"ncaab_lgb_{name}.txt"))
    xm = M3.frame()
    fits = {k: M3.fit(M3.market_rows(xm[xm.season.between(2024, 2026)], k)) for k in ("spread", "total")}
    rules = {"version": "ncaab-m4-2026-11-19", "ratings": p.__dict__, "features": cols,
             "spread": {"a": fits["spread"][0], "w": fits["spread"][1], "sd": fits["spread"][2], "ev_min": 0.02},
             "total": {"a": fits["total"][0], "w": fits["total"][1], "sd": fits["total"][2], "ev_min": 0.04},
             "ml_model": {"ev_min": 0.02}, "ml_mismatch": {"ev_min": 0.05}}
    (REF / "ncaab_rules.json").write_text(json.dumps(rules, indent=1, default=float))
    print(json.dumps({k: v for k, v in rules.items() if k != "features"}, indent=1, default=float))


if __name__ == "__main__":
    main()
